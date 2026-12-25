"""The sentinel: a resident watcher that costs no tokens and makes sure mail does not sit unread.

It fetches every mailbox (in parallel, one timeout each), applies the rules of sentinel_rules.py to each peer on its
own, stores the events per peer, and tells the human when nobody else deals with an event in time. Sessions that
handle mail can wait on it (`pigeon sentinel wait`) instead of polling.

    pigeon sentinel ensure      start the resident sentinel if none runs (safe to call often)
    pigeon sentinel status      what it sees: waiters, unread letters, events, budgets
    pigeon sentinel wait        block until there are events to handle (for a session; run it in the background)
    pigeon sentinel events      list events          pigeon sentinel ack ...      acknowledge handled events
    pigeon sentinel registry    show / set per-project status, duties, notes
    pigeon sentinel test-notify send a test message through the configured channel
    pigeon sentinel once        one evaluation, no daemon      daemon   run in the foreground      stop

Isolation: every peer has its own events, state, registry and notification budget (<peer state>/sentinel/). A session
scoped to some peers (--scope / PIGEON_SCOPE) sees only those; the resident sentinel itself is never scoped.
Exit codes: 0 ok, 1 failure, 2 usage, 3 already running, 4 refused (needs a human), 5 no sentinel is alive.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import __version__, notify as notifymod, proc
from .config import Config, Peer, effective_scope, load_config, pigeon_home, usual_home
from .letters import parse_tree
from .mail import is_seen, repo_of, steering_changes
from .sentinel_rules import HUMAN_ACTIONS, POLL_MAX_S, Settings, compose_message, evaluate, listed, moot
from .sentinel_store import (EventLog, LostLock, acquire_daemon_lock, beat_daemon, dlog, drop_tenure, dstate_load,
                             dstate_save, edit_registry, evaluator_state, gstate_load, gstate_save, hold_tenure,
                             home_dir, listener_view, load_registry, load_state, load_waiters, owner_state, peer_dir,
                             register, release_daemon_lock, save_registry, save_state, stamp_age, tenure_check,
                             this_host, waiters_of)
from .texts import text
from .util import (FileLock, PigeonError, clean_text, fmt_local, for_shell, parse_offset, read_id_set, read_json, safe, shown,
                   write_json)

DAEMON_ENV_KEEP = ('HOME', 'PATH', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ', 'TERM', 'SSH_AUTH_SOCK',
                   'GIT_SSH', 'GIT_SSH_COMMAND', 'XDG_CONFIG_HOME', 'TMPDIR')
PROGRESS_S = 0.5            # while a round waits for its fetches it looks up this often: asked to stop? heartbeat due?


def out(msg: str = '') -> None:
    print(msg, flush=True)


def err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class StopFlag:
    """What a signal handler sets, and what the waiting loops look at. `threading.Event.set()` takes the Event's own
    (non-reentrant) lock, so a handler that runs while the main thread is inside `Event.wait` or `Event.set` would wait
    for a lock that its own thread holds, for ever. This is a plain attribute: setting it takes no lock at all, and
    `wait` sleeps in slices of at most SLICE_S and looks at it between them (a sleep that a signal interrupts is
    resumed, so only the slice bounds how late a request to stop is noticed)."""
    SLICE_S = 0.5

    def __init__(self) -> None:
        self.on = False

    def set(self) -> None:
        self.on = True

    def is_set(self) -> bool:
        return self.on

    def wait(self, timeout: float) -> bool:
        """True when the flag is set, now or within `timeout` seconds."""
        end = time.monotonic() + timeout
        while not self.on:
            left = end - time.monotonic()
            if left <= 0:
                return False
            time.sleep(min(self.SLICE_S, left))
        return True


# ---------------------------------------------------------------------------------------------- snapshot

def collect_peer(S: Settings, peer: Peer, table: Dict[int, proc.Proc], waiters_all: List[Dict[str, Any]], now: float,
                 fetch_ok: Optional[bool], reg: Dict[str, Any], st: Dict[str, Any]) -> Dict[str, Any]:
    """Look at one peer: unread letters, waiters, owners, steering changes, unpushed commits. Read-only apart from the
    cache key it records in `st`."""
    snap: Dict[str, Any] = {'now': now, 'fetch_ok': fetch_ok, 'error': None, 'projects': None,
                            'waiters_known': bool(table), 'waiters': [], 'owners': {}, 'changed': None,
                            'sha': None, 'ahead': None, 'history': None}
    repo = repo_of(peer, background=True)
    paths: Optional[List[str]] = None
    try:
        paths = repo.ls_tree()
    except PigeonError as e:
        snap['error'] = str(e)
    if paths is not None:
        tree = parse_tree(paths)
        seen = read_id_set(peer.seen_path)
        snap['projects'] = {safe(k): {'incoming': v[peer.incoming],
                                      'unread': [i for i in v[peer.incoming] if not is_seen(seen, k, i)]}
                            for k, v in tree.items()}
        try:
            sha = repo.rev(repo.ref)
            snap['sha'] = sha
            try:
                bkey = (peer.baseline_path / 'reviewed.sha256').stat().st_mtime_ns
            except OSError:
                bkey = 0
            if [sha, bkey] != st.get('changed_key'):          # only when the remote or the baseline moved
                snap['changed'] = steering_changes(peer, repo, paths)
                st['changed_key'] = [sha, bkey]
            snap['ahead'] = repo.ahead_of_origin()
            prev = st.get('last_sha')
            if sha and prev and prev != sha:
                snap['history'] = history_check(repo, prev, sha)
            if sha:
                st['last_sha'] = sha
        except PigeonError:
            pass
    snap['waiters'] = waiters_of(waiters_all, peer.alias, S, table)
    for name, r in (reg.get('projects') or {}).items():
        lo = r.get('last_owner')
        if isinstance(lo, dict):
            alive, info = owner_state(S, table, lo)
            snap['owners'][name] = {'alive': alive, 'status': (info or {}).get('status'), 'info': info}
    return snap


IMMUTABLE_RE = re.compile(r'^[^/.][^/]*/(outbox|inbox|files)/([^/]+/)*[^/.][^/]*$')


def history_check(repo: Any, prev: str, sha: str) -> Optional[Dict[str, Any]]:
    """Between two states of origin/<branch>: was the history rewritten (the old state is not an ancestor of the new
    one), or was a letter / attachment that already existed changed or deleted? None: nothing wrong, or cannot tell
    (the old commit is gone from this clone)."""
    r = repo.run('merge-base', '--is-ancestor', prev, sha, check=False)
    if r.returncode == 1:
        return {'what': 'rewritten', 'paths': [], 'old': prev, 'new': sha}
    if r.returncode != 0:
        return None
    d = repo.run('diff', '--name-status', '--no-renames', prev, sha, check=False)
    if d.returncode != 0:
        return None
    bad, kinds = [], set()
    for ln in d.stdout.splitlines():
        status, _, path = ln.partition('\t')
        if status[:1] in ('M', 'D', 'T') and IMMUTABLE_RE.match(path):
            bad.append(path)
            kinds.add(status[:1])
    if not bad:
        return None
    return {'what': 'deleted' if kinds == {'D'} else 'modified', 'paths': bad, 'old': prev, 'new': sha}


ABORT_GRACE_S = 2.0         # a round that is given up asks its fetches to end (SIGTERM); after this long it kills them
ABORT_LIMIT_S = 10.0        # and it waits at most this long for them to be gone


class _Abort:
    """Set when a round is given up: its workers start no git command after that."""

    def __init__(self) -> None:
        self.on = False


def _stoppable(fn: Callable[..., Any], abort: _Abort, after: bool) -> Callable[..., Any]:
    def wrapper(*a: Any, **kw: Any) -> Any:
        if abort.on:
            raise PigeonError('stopped')
        r = fn(*a, **kw)
        if after and abort.on:              # the command that was in flight was ended by the stop: nothing after it
            raise PigeonError('stopped')
        return r
    return wrapper


def _no_new_commands(repo: Any, abort: _Abort) -> Any:
    """`repo` that starts no git command once `abort` is set. A worker whose command the stop has ended (the
    `git config` that `Repo._env` runs to see whether an ssh command is configured, say) would otherwise go on to start
    the fetch itself, and nobody would end that: the first scan for children had already been made. The methods are
    wrapped on the instance, so that the calls the repository makes to itself (`fetch` calls `run`) pass through too."""
    for name in ('_env', 'run', 'run_bytes'):
        fn = getattr(repo, name, None)
        if fn is not None:
            setattr(repo, name, _stoppable(fn, abort, after=(name == '_env')))
    return repo


def _end_fetches(pending: Iterable[Any], abort: _Abort) -> set:
    """Give up the fetches that have not finished: the ones not started never will, the others are sent SIGTERM (their
    process groups, and every child of this process), again at every look, and SIGKILL after ABORT_GRACE_S, for at most
    ABORT_LIMIT_S. A fetch that ignores SIGTERM, or one started a moment after the first look, does not keep the
    executor waiting for the whole fetch timeout. Returns the futures that are still running."""
    abort.on = True
    running = {f for f in pending if not f.cancel()}
    t0 = time.monotonic()
    while running and time.monotonic() - t0 < ABORT_LIMIT_S:
        sig = signal.SIGTERM if time.monotonic() - t0 < ABORT_GRACE_S else signal.SIGKILL
        proc.signal_groups(sig)
        proc.terminate_descendants(os.getpid(), sig=sig, ps_timeout=2.0)
        _, running = concurrent.futures.wait(running, timeout=PROGRESS_S)
    return running


def fetch_all(peers: List[Peer], S: Settings, progress: Optional[Callable[[], bool]] = None) -> Dict[str, bool]:
    """git fetch for every peer at once, each with its own timeout: a hung remote delays nobody else.
    `progress` is called every PROGRESS_S while fetches are still running; when it answers False (the sentinel was asked
    to stop) the fetches in flight are ended (see `_end_fetches`) and the peers not finished are left out of the result."""
    res: Dict[str, bool] = {}
    if not peers:
        return res
    abort = _Abort()

    def one(p: Peer) -> bool:
        try:
            return _no_new_commands(repo_of(p, background=True), abort).fetch(timeout=S.fetch_timeout)
        except Exception:      # noqa: BLE001 - one peer's failure must never stop the others
            return False

    ex = concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(peers)))
    pending: set = set()
    stuck: set = set()
    try:
        futs = {ex.submit(one, p): p.alias for p in peers}
        pending = set(futs)
        while pending:
            done, pending = concurrent.futures.wait(pending, timeout=PROGRESS_S,
                                                    return_when=concurrent.futures.FIRST_COMPLETED)
            for f in done:
                res[futs[f]] = f.result()
            if pending and progress is not None and not progress():
                stuck = _end_fetches(pending, abort)
                break
    except BaseException:              # Ctrl-C of `once`, say: the fetches in flight are not left to run on
        stuck = _end_fetches(pending, abort)
        raise
    finally:
        ex.shutdown(wait=not stuck)    # what could not be ended is not waited for either (the caller has to go on)
    return res


def run_peer(cfg: Config, S: Settings, peer: Peer, table: Dict[int, proc.Proc], waiters_all: List[Dict[str, Any]],
             now: float, observe_start: float, fetch_ok: Optional[bool]) -> Dict[str, Any]:
    """One evaluation of one peer: events are stored first, the de-duplication state after (a crash in between
    re-reports, never loses); events whose cause is gone are acknowledged."""
    peer_dir(peer).mkdir(parents=True, exist_ok=True, mode=0o700)
    reg = load_registry(peer)
    st = load_state(peer)
    snap = collect_peer(S, peer, table, waiters_all, now, fetch_ok, reg, st)
    events = evaluate(peer.alias, parse_offset(peer.id_offset), S, snap, reg, st, now, observe_start, this_host())
    elog = EventLog(peer_dir(peer))
    elog.append(events)
    save_state(peer, st)
    save_registry(peer, reg)
    gone = [e['seq'] for e in elog.unacked() if moot(e, snap, reg)]
    if gone:
        elog.ack(gone)
    elog.compact()
    return {'snap': snap, 'events': events, 'resolved': len(gone)}


def run_cycle(cfg: Config, S: Settings, peers: List[Peer], observe_start: float, do_fetch: bool = True,
              now: Optional[float] = None, progress: Optional[Callable[[], bool]] = None) -> Dict[str, Dict[str, Any]]:
    """Fetch and evaluate every peer. `progress`, when given, is asked between the slow steps whether to go on; False
    (the resident sentinel was asked to stop, or lost its lock) ends the round there and returns what is done."""
    now = time.time() if now is None else now
    table = proc.snapshot()
    waiters_all = load_waiters(cfg.home, S, table, now)
    fetched = fetch_all(peers, S, progress) if do_fetch else {}
    results: Dict[str, Dict[str, Any]] = {}
    for peer in peers:
        if progress is not None and not progress():
            break
        try:
            results[peer.alias] = run_peer(cfg, S, peer, table, waiters_all, now, observe_start,
                                           fetched.get(peer.alias))
        except LostLock:
            raise                 # this is not the sentinel any more: nothing else may be evaluated, let alone written
        except Exception as ex:   # noqa: BLE001 - a broken peer must not stop the others
            dlog(cfg.home, '[%s] cycle error: %s' % (peer.alias, ''.join(
                traceback.format_exception_only(type(ex), ex)).strip()[:300]))
            results[peer.alias] = {'error': type(ex).__name__, 'events': []}
    return results


# ---------------------------------------------------------------------------------------------- notifier

def grace_for(S: Settings, e: Dict[str, Any], attending: bool) -> float:
    human = e.get('action') in HUMAN_ACTIONS
    if attending:
        return S.grace_attending_human if human else S.grace_attending_window
    return S.grace_away_human if human else S.grace_away_window


def due_events(S: Settings, unacked: List[Dict[str, Any]], ds: Dict[str, Any], attending: bool, now: float
               ) -> List[Dict[str, Any]]:
    """Unacknowledged events whose grace period has passed. Each is told at most 1 + remind_max times, `remind_s`
    apart. After `notify_fail_max` failed tries in a row an event is set aside for `remind_s` and then tried again: a
    service that was down for a few rounds must not cost the human the event for good. A time written before the clock
    was set back counts as long ago (stamp_age), so none of this is postponed by the size of the jump."""
    res = []
    for e in unacked:
        n = ds['notified'].get(str(e['seq'])) or {}
        if n.get('n', 0) > S.remind_max:
            continue
        if n.get('fails', 0) >= S.notify_fail_max and stamp_age(now, n.get('fail_ts')) < S.remind_s:
            continue
        if stamp_age(now, e.get('ts') or now) < grace_for(S, e, attending):
            continue
        if n.get('n', 0) >= 1 and stamp_age(now, n.get('ts') or 0) < S.remind_s:
            continue
        res.append(e)
    return res


def rate_ok(sent: List[Any], per_hour: int, per_day: int, now: float) -> bool:
    """Is there budget left for one more message? `sent` are the times of the messages that went out. One written before
    the clock was set back counts as long ago (stamp_age), or the budget would stay used up until the clock caught up."""
    ages = [a for a in (stamp_age(now, t) for t in sent) if a < 86400]
    return sum(1 for a in ages if a < 3600) < per_hour and len(ages) < per_day


def channel_of(cfg: Config, peer: Peer) -> Optional[Dict[str, Any]]:
    """A peer's own notification channel wins over the global one."""
    return peer.notify or cfg.notify or None


def notifier_step(cfg: Config, S: Settings, peer: Peer, table: Dict[int, proc.Proc], now: float,
                  gstate: Dict[str, Any]) -> Dict[str, Any]:
    """The daemon's second job: when nobody deals with an event in time, tell the human. Budgets are per peer (a
    chatty collaborator cannot use up the messages of the others) and, on top, one total."""
    elog = EventLog(peer_dir(peer))
    unacked = elog.unacked()
    ds = dstate_load(peer)
    live = {str(e['seq']) for e in unacked}
    ds['notified'] = {k: v for k, v in ds['notified'].items() if k in live}
    ds['sent'] = [t for t in ds['sent'] if stamp_age(now, t) < 86400]
    view = listener_view(cfg.home, peer.alias, S, table, now)
    due = due_events(S, unacked, ds, view['attending'], now)
    res: Dict[str, Any] = {'unacked': len(unacked), 'due': len(due), 'sent': False}
    spec = channel_of(cfg, peer)
    if due:
        if not notifymod.configured(spec):
            res['skipped'] = 'no notification channel configured'
        elif not rate_ok(ds['sent'], S.rate_hour, S.rate_day, now):
            res['skipped'] = 'rate limit (this peer)'
        elif not rate_ok(gstate['sent'], S.rate_hour_total, S.rate_day_total, now):
            res['skipped'] = 'rate limit (total)'
        else:
            # the message names `told` and only counts the rest: only the named ones have been told (a coordinator
            # reads `daemon_notified` as "do not push this again"); the others are due again for the next message
            told = listed(due)
            reminder = any((ds['notified'].get(str(e['seq'])) or {}).get('n', 0) >= 1 for e in told)
            tenure_check()                          # a sentinel that has been replaced tells nobody: the new one will
            ok, why = notifymod.send(spec, compose_message(peer.alias, due, cfg.language, reminder))
            for e in told:
                n = ds['notified'].setdefault(str(e['seq']), {'n': 0, 'fails': 0, 'ts': 0})
                if ok:
                    n['n'] += 1
                    n['ts'] = now
                    n['fails'] = 0                  # it got through: the earlier failures say nothing any more
                else:
                    n['fails'] += 1
                    n['fail_ts'] = now
            if ok:
                ds['sent'].append(now)
                gstate['sent'].append(now)
            res['sent'] = ok
            dlog(cfg.home, '[%s] notify %s (%s): seqs %s%s' % (
                peer.alias, 'ok' if ok else 'FAILED', why, [e['seq'] for e in told],
                ' and %d more for the next message' % (len(due) - len(told)) if len(due) > len(told) else ''))
    dstate_save(peer, ds)
    return res


# ------------------------------------------------------------------------------------- daemon life cycle

def launcher() -> Path:
    return Path(__file__).resolve().parent.parent / 'bin' / 'pigeon'


def notify_env_names(cfg: Config) -> List[str]:
    """The environment variables the configured webhooks read their URL from (`url_env`): the global channel's and
    every mailbox's own."""
    names = set()
    for spec in [cfg.notify] + [p.notify for p in cfg.peers.values()]:
        wh = spec.get('webhook') if isinstance(spec, dict) else None
        if isinstance(wh, dict) and wh.get('url_env'):
            names.add(str(wh['url_env']))
    return sorted(names)


def daemon_env(home: Path, keep: Iterable[str] = ()) -> Dict[str, str]:
    """The environment of the resident process: what it needs to run git, and nothing a session left behind (an agent
    session sets variables that would follow a long-lived child around). `keep` names the exceptions the configuration
    asks for: the variables a webhook reads its URL from (notify_env_names); `test-notify` in a shell finds such a
    variable, and the resident process, which would not, then never delivers anything."""
    env = {k: os.environ[k] for k in DAEMON_ENV_KEEP if os.environ.get(k)}
    env.update({k: os.environ[k] for k in keep if os.environ.get(k) and k != 'PIGEON_SCOPE'})
    env.update({k: v for k, v in os.environ.items() if k.startswith('PIGEON_') and k != 'PIGEON_SCOPE'})
    env['PIGEON_HOME'] = str(home)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return env


def ensure_skip(cfg: Config) -> Optional[str]:
    """Why `ensure` must not start a sentinel here (None: it may)."""
    job = os.environ.get('SLURM_JOB_ID')
    if job:
        return ('not starting the sentinel inside a Slurm job (%s): it would vanish with the job; run `ensure` from a '
                'login shell' % job)
    off = home_dir(cfg.home) / 'disabled'
    if off.exists():
        return 'automatic start is switched off (%s exists): delete it, then run `ensure`' % off
    if not cfg.peers:
        return 'no peers configured yet: nothing to watch (run `pigeon join` or `pigeon create` first)'
    return None


def running_text(es: Dict[str, Any]) -> str:
    return 'the sentinel is running (pid %s on %s, heartbeat %d s ago)' % (es['pid'], es['host'], es['age'])


def do_ensure(cfg: Config, S: Settings, quiet: bool = False, announce: bool = False,
              poll: Optional[float] = None) -> Tuple[int, str]:
    """Start the sentinel when none runs. (exit code, message); the message is '' when all is well and `quiet`.
    Callers are serialised (ensure.lock): two of them never start two sentinels. A refusal is always said."""
    es = evaluator_state(cfg.home, S, proc.snapshot(), time.time())
    if es['fresh']:
        return 0, '' if quiet else running_text(es)
    why = ensure_skip(cfg)
    if why:
        return 4, why
    try:
        with FileLock(home_dir(cfg.home) / 'ensure.lock', timeout=60.0, stale_s=120.0):
            return _ensure_locked(cfg, S, quiet, announce, poll)
    except TimeoutError:
        return 1, 'another `ensure` is running (ensure.lock); try again in a moment'


def _ensure_locked(cfg: Config, S: Settings, quiet: bool, announce: bool, poll: Optional[float]) -> Tuple[int, str]:
    es = evaluator_state(cfg.home, S, proc.snapshot(), time.time())
    if es['alive'] and not es['fresh'] and es['age'] is None:     # just started: its first heartbeat is a moment away
        end = time.time() + 10
        while time.time() < end and not es['fresh']:
            time.sleep(0.3)
            es = evaluator_state(cfg.home, S, proc.snapshot(), time.time())
    if es['alive']:
        if es['fresh']:
            return 0, '' if quiet else running_text(es)
        return 1, ('the sentinel (pid %s) has not written a heartbeat for %s s: it looks stuck. Not touching it: run '
                   '`pigeon sentinel stop`, then `ensure`' % (es['pid'], 'N/A' if es['age'] is None
                                                               else round(es['age'])))
    hd = home_dir(cfg.home)
    hd.mkdir(parents=True, exist_ok=True, mode=0o700)
    argv = [sys.executable, str(launcher()), '--home', str(cfg.home), 'sentinel', 'daemon']
    if poll:
        argv += ['--poll', str(poll)]
    try:
        logf = open(str(hd / 'daemon.out'), 'ab')
        try:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
                             env=daemon_env(cfg.home, notify_env_names(cfg)),
                             start_new_session=True, close_fds=True, cwd=str(hd))
        finally:
            logf.close()
    except OSError as ex:
        return 4, 'could not start the sentinel: %s' % type(ex).__name__
    end = time.time() + S.ensure_wait_s
    while time.time() < end:
        es = evaluator_state(cfg.home, S, proc.snapshot(), time.time())
        if es['fresh']:
            break
        time.sleep(0.3)
    else:
        return 1, 'asked for the sentinel to start, but no heartbeat within %d s: see %s and %s' % (
            int(S.ensure_wait_s), hd / 'daemon.log', hd / 'daemon.out')
    dlog(cfg.home, 'ensure: started the sentinel (pid %s)' % es['pid'])
    if announce and notifymod.configured(cfg.notify):
        notifymod.send(cfg.notify, text(cfg.language, 'started'))
    return 0, '' if quiet else 'the sentinel was started (pid %s)' % es['pid']


def cmd_ensure(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    code, msg = do_ensure(cfg, S, quiet=args.quiet, announce=args.announce, poll=args.poll)
    if msg:
        (err if code else out)(msg)
    return code


def cmd_stop(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    es = evaluator_state(cfg.home, S, proc.snapshot(), time.time())
    if not es['alive']:
        out('the sentinel is not running')
        return 0
    if not es['local']:
        err('the sentinel runs on %s (pid %s): stop it there' % (es['host'], es['pid']))
        return 3
    try:
        os.kill(int(es['pid']), signal.SIGTERM)
    except (OSError, ValueError, TypeError):
        pass
    end = time.monotonic() + 15.0             # by a clock that cannot be set back, and not by counting rounds
    while True:
        # every look is held to the time that is left: a `ps` that takes 20 s must not stretch the 15 s to 35
        table = proc.snapshot(timeout=max(0.5, min(20.0, end - time.monotonic())))
        if not evaluator_state(cfg.home, S, table, time.time())['alive']:
            out('the sentinel was stopped')
            return 0
        if time.monotonic() >= end:
            break
        time.sleep(min(0.25, max(0.0, end - time.monotonic())))
    err('the sentinel (pid %s) did not stop within 15 s: it was asked to, and ends when the step it is in (a notification '
        'that is being sent) is over; `pigeon sentinel status` shows whether it has' % es['pid'])
    return 1


class Pulse:
    """The heartbeat of the resident sentinel, and the check that it still holds daemon.lock. A round can take long: a
    notification command may run for minutes, a webhook is bounded only per socket operation, a hung remote is waited for
    until its timeout, and every one of these can follow the other. Another machine that shares the home can only go by
    the heartbeat, and `fresh_limit` is not far above two minutes: so the heartbeat does not depend on the rounds. A
    thread of its own (`start`) renews it, and re-checks the lock in the same critical section, every EVERY_S seconds
    whatever the main thread is doing. When the lock is somebody else's now it sets `lost` and `stop`, and writes nothing.
    The main thread also calls `beat` (before every round, and after it with what it did) and `tick` (between the slow
    steps: False means stop what you are doing)."""
    EVERY_S = 15.0                      # the longest a heartbeat is left alone

    def __init__(self, home: Path, S: Settings, started: float, stop: Any, mode: str = 'daemon'):
        self.home, self.S, self.started, self.stop, self.mode = home, S, started, stop, mode
        self.cycle = 0                  # rounds finished
        self.extra: Dict[str, Any] = {}  # what the last finished round reported
        self.last = 0.0                 # when the heartbeat was written last
        self.lost = False               # the lock is somebody else's now
        self._mu = threading.Lock()     # one heartbeat at a time, from whichever thread
        self._quit = StopFlag()
        self._closed = False
        self._thread: Optional[threading.Thread] = None

    def beat(self, **extra: Any) -> bool:
        """Write the heartbeat, unless another sentinel holds the lock now: then `stop` is set and the answer is False
        (its heartbeat is not touched). The lock is checked and the heartbeat written in one critical section; when that
        cannot be had, nothing is written (and the sentinel carries on: the next beat looks again)."""
        with self._mu:
            if self.lost:
                return False
            if self._closed:
                return True
            if extra:
                self.extra = extra
            try:
                holder = beat_daemon(self.home, self.S, mode=self.mode, version=__version__, started=self.started,
                                     cycle=self.cycle, **self.extra)
            except (OSError, TimeoutError, PigeonError) as ex:
                dlog(self.home, 'heartbeat not written (daemon.lock could not be checked): %s' % ex)
                return True
            if holder is not None:
                self.lost = True
                dlog(self.home, 'lost the daemon lock to pid %s on %s: stopping (two sentinels would report everything '
                                'twice)' % (holder.get('pid'), holder.get('host')))
                self.stop.set()
                return False
            self.last = time.time()
            return True

    def tick(self) -> bool:
        """The `progress` of a round: False means stop what you are doing."""
        if self.stop.is_set() or self.lost:
            return False
        return self.beat() if time.time() - self.last >= self.EVERY_S else True

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name='pigeon-heartbeat', daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._quit.wait(self.EVERY_S):
            if not self.beat():
                return                  # the lock is lost: `stop` is set, and there is nothing more to write

    def close(self) -> None:
        """End the thread, and wait for the beat it may be in: after this nothing is written, so that the lock can be
        released without a late beat taking it again."""
        self._closed = True
        self._quit.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=20.0)


def poll_arg(text: str) -> float:
    """`--poll`: seconds between rounds. Finite, above 0 and at most POLL_MAX_S; anything else is a usage error."""
    try:
        x = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError('%r is not a number' % text)
    if not math.isfinite(x) or not 0 < x <= POLL_MAX_S:
        raise argparse.ArgumentTypeError('%s is not a number of seconds above 0 and at most %d' % (text, POLL_MAX_S))
    return x


def cmd_daemon(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    if args.poll:
        S.poll = float(args.poll)
    holder = acquire_daemon_lock(cfg.home, S)
    if holder:
        err('a sentinel is already running (pid %s on %s); not starting another' % (holder.get('pid'),
                                                                                   holder.get('host')))
        return 3
    stop = StopFlag()

    def _stop(signum: int, frame: Any) -> None:
        stop.set()                              # a plain flag: a handler must not take a lock (see StopFlag)

    olds: Dict[int, Any] = {}
    started = time.time()
    cycle = errors = 0
    pulse = Pulse(cfg.home, S, started, stop)
    cur_cfg, cur_S = cfg, S
    try:
        olds.update({s: signal.signal(s, _stop) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)})
        hold_tenure(cfg.home, S)
        pulse.start()
        dlog(cfg.home, 'daemon start: pid %d on %s, poll %.0f s, kit %s' % (os.getpid(), this_host(), S.poll,
                                                                              __version__))
        out('pigeon sentinel started: pid %d (log: %s)' % (os.getpid(), home_dir(cfg.home) / 'daemon.log'))
        while not stop.is_set():
            if not pulse.beat():                 # the first heartbeat, and before every round: still the one sentinel?
                break
            extra: Dict[str, Any] = {}
            try:
                try:                             # `peers add` and settings changes take effect without a restart
                    cur_cfg = load_config(cfg.home, scope='')
                    cur_S = Settings.from_config(cur_cfg.sentinel)
                    if args.poll:
                        cur_S.poll = float(args.poll)
                except PigeonError as ex:
                    dlog(cfg.home, 'config not reloaded: %s' % ex)
                pulse.S = cur_S
                peers = [p for _, p in sorted(cur_cfg.peers.items())]
                results = run_cycle(cur_cfg, cur_S, peers, started, do_fetch=not args.no_fetch, progress=pulse.tick)
                if stop.is_set():
                    break                        # cut short: what is half evaluated is evaluated again by the next one
                table = proc.snapshot()
                gstate = gstate_load(cfg.home)
                gstate['sent'] = [t for t in gstate['sent'] if stamp_age(time.time(), t) < 86400]
                # the peer that was told least recently goes first when the total budget is short
                order = sorted(peers, key=lambda p: (dstate_load(p)['sent'] or [0])[-1])
                notes = {}
                for p in order:
                    if not pulse.tick():
                        break
                    try:
                        notes[p.alias] = notifier_step(cur_cfg, cur_S, p, table, time.time(), gstate)
                    except LostLock:
                        raise
                    except Exception as ex:   # noqa: BLE001
                        dlog(cfg.home, '[%s] notifier error: %s' % (p.alias, type(ex).__name__))
                gstate_save(cfg.home, gstate)
                errors = 0
                extra = {'peers': len(peers), 'new_events': sum(len(r.get('events') or []) for r in results.values()),
                         'failed_peers': sorted(a for a, r in results.items() if r.get('error')),
                         'sent': sum(1 for n in notes.values() if n.get('sent'))}
            except LostLock as ex:
                dlog(cfg.home, 'lost the daemon lock (%s): stopping, nothing more is written' % ex)
                pulse.lost = True
                break
            except Exception as ex:   # noqa: BLE001 - a resident process must outlive any single bad cycle
                errors += 1
                dlog(cfg.home, 'cycle error #%d: %s' % (errors, ''.join(
                    traceback.format_exception_only(type(ex), ex)).strip()[:300]))
                extra = {'error': 'cycle: %s' % type(ex).__name__}
            cycle += 1
            pulse.cycle = cycle
            pulse.beat(**extra)
            if args.max_cycles and cycle >= args.max_cycles:
                break
            stop.wait(cur_S.poll if not errors else min(300.0, cur_S.poll * (1 + errors)))
    finally:
        pulse.close()                            # before the lock is let go: no late beat may take it again
        drop_tenure()
        dlog(cfg.home, 'daemon stop after %d cycles' % cycle)
        release_daemon_lock(cfg.home)
        for s, h in olds.items():
            signal.signal(s, h)
    return 0


def evaluation_problem(r: Dict[str, Any]) -> Optional[str]:
    """Why one mailbox's result of `run_cycle` cannot be reported as "nothing new" (None: it can)."""
    if r.get('error'):
        return 'evaluation failed: %s' % r['error']
    snap = r.get('snap') or {}
    if snap.get('error'):
        return 'cannot read the mailbox: %s' % shown(snap['error'], 200)
    if snap.get('fetch_ok') is False:
        return 'git fetch failed: what is reported is the local clone as it was, possibly out of date'
    return None


def cmd_once(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    """One evaluation without a resident sentinel (no notifications). Refuses while a sentinel runs: two evaluators
    on the same state would report things twice. Exit 1, and no "no new events", when a mailbox could not be evaluated.
    While it runs it is the evaluator like any other: it holds daemon.lock, keeps a heartbeat (mode `once`) so that a
    round that takes minutes is not taken for a dead sentinel by another machine, and writes nothing after it has lost
    the lock."""
    holder = acquire_daemon_lock(cfg.home, S)
    if holder:
        err('a sentinel is running (pid %s on %s): use `events` / `status`' % (holder.get('pid'), holder.get('host')))
        return 3
    pulse = Pulse(cfg.home, S, time.time(), StopFlag(), mode='once')
    try:
        hold_tenure(cfg.home, S)
        if pulse.beat():
            pulse.start()
        try:
            peers = pick_peers(cfg, args.peer)
            results = run_cycle(cfg, S, peers, time.time(), do_fetch=not args.no_fetch, progress=pulse.tick)
        except LostLock as ex:
            err('the sentinel lock was taken over while this ran (%s): stopped, nothing more was written' % ex)
            return 1
        if pulse.lost:
            err('the sentinel lock was taken over while this ran: stopped, the evaluation is not complete')
            return 1
        n = failed = 0
        for alias, r in sorted(results.items()):
            for e in r.get('events') or []:
                n += 1
                out('%s %s %s' % (alias, e['event'], json.dumps(
                    {k: v for k, v in e.items() if k not in ('hint', 'peer', 'event')},
                    ensure_ascii=False, sort_keys=True)))
            problem = evaluation_problem(r)
            if problem:
                failed += 1
                err('[%s] %s' % (alias, problem))
        if failed:
            err('%d of %d mailbox(es) could not be evaluated completely: that is not "no new events"' % (
                failed, len(results)))
            return 1
        if not n:
            out('no new events')
        return 0
    finally:
        pulse.close()
        drop_tenure()
        release_daemon_lock(cfg.home)


# -------------------------------------------------------------------------------------- for sessions

def pick_peers(cfg: Config, alias: Optional[str]) -> List[Peer]:
    if alias:
        return [cfg.peer(alias)]
    return [p for _, p in sorted(cfg.peers.items())]


def load_delivered(peer: Peer) -> Dict[str, float]:
    d = read_json(peer_dir(peer) / 'delivered.json', {})
    return d if isinstance(d, dict) else {}


def mark_delivered(peer: Peer, seqs: List[int], now: float) -> None:
    with FileLock(peer_dir(peer) / 'delivered.lock'):
        d = load_delivered(peer)
        live = {str(e['seq']) for e in EventLog(peer_dir(peer)).unacked()}
        d = {k: v for k, v in d.items() if k in live}
        for s in seqs:
            d[str(s)] = now
        write_json(peer_dir(peer) / 'delivered.json', d)


def undelivered(S: Settings, peer: Peer, now: float) -> List[Dict[str, Any]]:
    """Unacknowledged events not handed to a listener within `redeliver_s` (at-least-once without a hot loop for a
    session that forgets to acknowledge)."""
    d = load_delivered(peer)
    return [e for e in EventLog(peer_dir(peer)).unacked()
            if stamp_age(now, d.get(str(e['seq']), 0)) >= S.redeliver_s]


def claim_undelivered(S: Settings, peer: Peer, now: float) -> List[Dict[str, Any]]:
    """What `wait` hands to its caller: the events not handed to a listener lately, chosen AND marked as handed over in
    one critical section. Two listeners (two sessions on the same mailbox) that look at the same moment cannot both be
    given the same event: whoever takes `delivered.lock` first gets it, and the other one finds it marked."""
    with FileLock(peer_dir(peer) / 'delivered.lock'):
        d = load_delivered(peer)
        unacked = EventLog(peer_dir(peer)).unacked()
        evs = [e for e in unacked if stamp_age(now, d.get(str(e['seq']), 0)) >= S.redeliver_s]
        if not evs:
            return []
        live = {str(e['seq']) for e in unacked}
        d = {k: v for k, v in d.items() if k in live}
        for e in evs:
            d[str(e['seq'])] = now
        write_json(peer_dir(peer) / 'delivered.json', d)
        return evs


def called(cfg: Config) -> str:
    """`pigeon` with what this command was told by its options or its environment: one that is printed to be pasted is about the
    same settings and the same mailboxes, in another folder and in a shell without these variables too."""
    home = cfg.home.absolute()             # (as it was given: what `..` after a link means is not for the text to decide)
    found = home == usual_home().absolute() and not os.environ.get('PIGEON_HOME')         # without being told
    return ' '.join(['pigeon'] + ([] if found else ['--home', for_shell(home)])
                    + (['--scope', ','.join(cfg.scope)] if cfg.scope else []))


def emit(cfg: Config, asked: Optional[str], peers_events: List[Tuple[Peer, List[Dict[str, Any]]]]) -> int:
    """Print the events and what to do after them. `asked`: the --peer this command was called with. To listen again is
    to listen to the same mailboxes again: neither only to the one that had something this time, nor to more."""
    total = sum(len(evs) for _, evs in peers_events)
    out('PIGEON_SENTINEL_EVENTS %d' % total)
    for peer, evs in peers_events:
        ds = dstate_load(peer)
        for e in evs:
            e2 = {k: v for k, v in e.items() if k != 'hint'}
            nt = ds['notified'].get(str(e['seq']))
            if isinstance(nt, dict) and nt.get('n'):
                e2['daemon_notified'] = fmt_local(nt.get('ts') or 0)
            out(json.dumps(e2, ensure_ascii=False, sort_keys=True))
            out('  -> %s' % e.get('hint', ''))
    names = sorted({p.alias for p, evs in peers_events if evs})
    out('After handling: %s sentinel ack %s... (or --all). Then re-arm: %s sentinel wait%s' % (
        called(cfg), '--peer %s <seq>' % names[0] if len(names) == 1 else '<mailbox>#<seq>',
        called(cfg), ' --peer %s' % asked if asked else ''))
    return total


def cmd_wait(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    """What a session that handles mail runs in the background: it returns (printing the events) when there is
    something to handle. It does not evaluate anything itself. Its registration tells the sentinel that a session is
    attending, so the human is not told about what the session is about to handle."""
    peers = pick_peers(cfg, args.peer)
    every = not (cfg.scope or args.peer)
    reg = register(cfg.home, 'listeners', S.sessions_dir, peers=None if every else [p.alias for p in peers])
    stop = StopFlag()
    olds = {s: signal.signal(s, lambda *_: stop.set()) for s in (signal.SIGTERM, signal.SIGINT)}
    t0 = time.time()
    down_since: Optional[float] = None
    last_ensure = 0.0
    try:
        while not stop.is_set():
            now = time.time()
            if every:                                 # also the ones registered since: that is what its registration says
                try:
                    peers = pick_peers(load_config(cfg.home, scope=''), None)
                except PigeonError:
                    pass                              # not readable just now: go on with the ones it knows
            batch = []
            broken: Optional[PigeonError] = None
            for p in peers:
                try:
                    if not undelivered(S, p, now):    # a look that takes no lock: most rounds have nothing for anybody
                        continue
                    evs = claim_undelivered(S, p, now)   # chosen again under the lock: another listener may have them
                except PigeonError as ex:             # its events cannot be read: said below, after those of the others
                    broken = broken or ex
                    continue
                except (TimeoutError, OSError) as ex:
                    dlog(cfg.home, 'wait: events of [%s] not claimed: %s' % (p.alias, type(ex).__name__))
                    continue
                if evs:
                    batch.append((p, evs))
            if batch:
                if reg:
                    reg.touch(woken_at=now, done=True)
                emit(cfg, args.peer, batch)
                return 0
            if broken:
                raise broken
            if reg:
                reg.touch()
            es = evaluator_state(cfg.home, S, proc.snapshot(), now)
            out_of_time = bool(args.max_seconds) and now - t0 >= args.max_seconds
            if es['fresh']:
                down_since = None
            else:
                down_since = down_since or now
                may_start = not (args.no_ensure or cfg.scope)
                if may_start and now - last_ensure >= 60:
                    last_ensure = now
                    code, msg = do_ensure(cfg, S, quiet=True)
                    if code:
                        dlog(cfg.home, 'wait: ensure failed (%d): %s' % (code, msg))
                    else:
                        down_since = None            # it is up now: the next round sees its heartbeat
                # No sentinel for `wait_down_s`, or none when a bounded wait runs out of time: whoever asked for an
                # answer within N seconds must not be told "idle" about a sentinel that is not there.
                if down_since is not None and (now - down_since >= S.wait_down_s or out_of_time):
                    out('PIGEON_SENTINEL_DOWN no sentinel is alive%s: see `pigeon sentinel status` and %s' % (
                        ' and `ensure` could not start one' if may_start else
                        ' (this wait does not start one because of --no-ensure or a scope; run `pigeon sentinel '
                        'ensure` in an unscoped shell)', home_dir(cfg.home) / 'daemon.log'))
                    return 5
            if out_of_time:
                out('PIGEON_SENTINEL_IDLE')
                return 0
            stop.wait(S.listen_poll_s)
        return 0
    finally:
        if reg:
            reg.touch(done=True)
        for s, h in olds.items():
            signal.signal(s, h)


def of_each(peers: List[Peer], body: Callable[[EventLog], List[Dict[str, Any]]]
            ) -> Tuple[List[Tuple[Peer, List[Dict[str, Any]]]], Optional[PigeonError]]:
    """The events that `body` finds in the log of each mailbox, and the first trouble with a log that cannot be read: it does not
    keep the others from what was asked for, and is raised when that is done."""
    rows, broken = [], None
    for p in peers:
        try:
            evs = body(EventLog(peer_dir(p)))
        except PigeonError as ex:
            broken = broken or ex
            continue
        if evs:
            rows.append((p, evs))
    return rows, broken


def cmd_events(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    rows, broken = of_each(pick_peers(cfg, args.peer), lambda log: log.read()[-50:] if args.all else log.unacked())
    if args.json:
        out(json.dumps([e for _, evs in rows for e in evs], ensure_ascii=False, indent=2, sort_keys=True))
    elif rows:
        emit(cfg, args.peer, rows)
    elif not broken:
        out('no events' if args.all else 'no unacknowledged events')
    if broken:
        raise broken
    return 0


def cmd_ack(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    n = 0
    if args.all:
        rows, broken = of_each(pick_peers(cfg, args.peer), EventLog.ack_all)
        out('acknowledged %d event(s)' % sum(len(evs) for _, evs in rows))
        if broken:
            raise broken
        return 0
    if not args.seqs:
        raise PigeonError('give event numbers (e.g. `ack 12 13`, or `ack <peer>#12`), or use --all', code=2)
    by_peer: Dict[str, List[int]] = {}
    for tok in args.seqs:
        alias, _, num = tok.rpartition('#')
        alias = alias or args.peer or ''
        if not alias:
            if len(cfg.peers) != 1:
                raise PigeonError('several mailboxes: write <peer>#<number> or pass --peer')
            alias = next(iter(cfg.peers))
        try:
            by_peer.setdefault(alias, []).append(int(num))
        except ValueError:
            raise PigeonError('%r is not an event number' % tok, code=2)
    logs: Dict[str, EventLog] = {}
    for alias, seqs in by_peer.items():              # check everything first: a wrong number must not be remembered
        log = logs[alias] = EventLog(peer_dir(cfg.peer(alias)))
        known, floor = {e['seq'] for e in log.read()}, log.cursor()
        unknown = [s for s in seqs if s not in known and s > floor]
        if unknown:
            raise PigeonError('%s: there is no event number %s (`pigeon sentinel events --all` lists them); nothing was '
                              'acknowledged' % (alias, ', '.join(str(s) for s in unknown)), code=2)
    for alias, seqs in by_peer.items():
        logs[alias].ack(seqs)
        n += len(seqs)
    out('acknowledged %d event(s)' % n)
    return 0


def cmd_registry(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    if args.reg_cmd == 'set':
        peer, project = cfg.one_target(args.target, args.peer)
        if not project:
            raise PigeonError('name the project: registry set <peer>/<project> ...', code=2)
        changes: Dict[str, Any] = {}
        if args.status:
            changes['status'] = args.status
        if args.note is not None:
            changes['note'] = args.note
        if args.watch is not None:
            changes['watch'] = args.watch
        cur = load_registry(peer)['projects'].get(project) or {}
        duties = [] if args.clear_duties else list(cur.get('duties') or [])
        if args.duty:
            duties += [d for d in args.duty if d not in duties]
        if args.clear_duties or args.duty:
            changes['duties'] = duties
        r = edit_registry(peer, project, **changes)
        out('%s/%s: status=%s watch=%s duties=%d note=%s' % (peer.alias, project, r.get('status'), r.get('watch', False),
                                                            len(r.get('duties') or []), clean_text(r.get('note'), 40)))
        return 0
    for p in pick_peers(cfg, args.peer):
        reg = load_registry(p)
        out('[%s]' % p.alias)
        for name, r in sorted(reg['projects'].items()):
            lo = r.get('last_owner') or {}
            out('  %-28s status=%s watch=%s duties=%d last waiter=%s owner=%s%s' % (
                name, r.get('status'), r.get('watch', False), len(r.get('duties') or []),
                fmt_local(r['last_waiter_seen']) if r.get('last_waiter_seen') else '-',
                clean_text(lo.get('name'), 30) or '-',
                '  note: %s' % clean_text(r.get('note'), 50) if r.get('note') else ''))
        if not reg['projects']:
            out('  (no projects seen yet)')
    return 0


def cmd_test_notify(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    spec = channel_of(cfg, pick_peers(cfg, args.peer)[0]) if (args.peer or cfg.scope) else cfg.notify
    if not notifymod.configured(spec):
        err('no notification channel configured. Set one with, e.g.:\n'
            '  pigeon config set notify \'{"command": ["/path/to/your-notifier", "{message}"]}\'\n'
            'or a webhook:\n'
            '  pigeon config set notify \'{"webhook": {"kind": "slack", "url_file": "~/.config/pigeon/webhook.url"}}\'')
        return 1
    ok, why = notifymod.send(spec, text(cfg.language, 'test'))
    out('%s (%s): %s' % ('sent' if ok else 'FAILED', notifymod.describe(spec), why))
    return 0 if ok else 1


# ----------------------------------------------------------------------------------------------- status

def build_status(cfg: Config, S: Settings, peers: List[Peer]) -> Dict[str, Any]:
    now = time.time()
    table = proc.snapshot()
    es = evaluator_state(cfg.home, S, table, now)
    waiters_all = load_waiters(cfg.home, S, table, now)
    gs = gstate_load(cfg.home)
    res: Dict[str, Any] = {
        'sentinel': {k: es[k] for k in ('alive', 'fresh', 'pid', 'host', 'age')},
        'ps_available': bool(table), 'sessions_dir': str(S.sessions_dir) if S.sessions_dir else None,
        'notify': notifymod.describe(cfg.notify), 'scoped': cfg.scope or None,
        'sent_24h_total': len([t for t in gs['sent'] if isinstance(t, (int, float)) and now - t < 86400]),
        'peers': {}}
    for p in peers:
        reg = load_registry(p)
        st = dict(load_state(p))
        snap = collect_peer(S, p, table, waiters_all, now, None, reg, st)
        elog = EventLog(peer_dir(p))
        ds = dstate_load(p)
        view = listener_view(cfg.home, p.alias, S, table, now)
        projs = {}
        for name, pr in (snap['projects'] or {}).items():
            r = reg['projects'].get(name) or {}
            ws = [w for w in snap['waiters'] if w['projects'] is None or name in w['projects']]
            projs[name] = {'unread': len(pr['unread']), 'status': r.get('status', 'active'),
                           'duties': len(r.get('duties') or []), 'watch': bool(r.get('watch')),
                           'waiters': [{'pid': w['pid'], 'owner': (w.get('owner') or {}).get('name'),
                                        'owner_status': (w.get('owner') or {}).get('status')} for w in ws]}
        un = elog.unacked()
        res['peers'][p.alias] = {
            'me': p.me, 'other': p.other, 'role': p.role, 'channel': notifymod.describe(channel_of(cfg, p)),
            'own_channel': bool(p.notify), 'projects': projs, 'error': snap['error'],
            'unacked': [{'seq': e['seq'], 'event': e['event'], 'project': e.get('project'), 'at': e.get('at')}
                        for e in un[:10]],
            'unacked_count': len(un), 'listener': {'listening': view['listening'], 'attending': view['attending']},
            'sent_24h': len([t for t in ds['sent'] if isinstance(t, (int, float)) and now - t < 86400]),
            'ahead': snap['ahead'], 'fetch_fails': st.get('fetch_fails', 0)}
    return res


def cmd_status(cfg: Config, S: Settings, args: argparse.Namespace) -> int:
    s = build_status(cfg, S, pick_peers(cfg, args.peer))
    if args.json:
        out(json.dumps(s, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    sn = s['sentinel']
    if sn['fresh']:
        out('sentinel: running (pid %s on %s, heartbeat %d s ago)' % (sn['pid'], sn['host'], sn['age']))
    elif sn['alive']:
        out('sentinel: ALIVE BUT NOT UPDATING (pid %s on %s): `pigeon sentinel stop`, then `ensure`'
            % (sn['pid'], sn['host']))
    else:
        out('sentinel: NOT RUNNING: start it with `pigeon sentinel ensure`')
    out('process table: %s | agent sessions: %s | notifications: %s%s' % (
        'ok' if s['ps_available'] else '`ps` unavailable (waiters cannot be seen)',
        s['sessions_dir'] or 'none known (no owner information)', s['notify'],
        ' | scoped to %s' % ', '.join(s['scoped']) if s['scoped'] else ''))
    for alias, p in sorted(s['peers'].items()):
        out('[%s] me=%s other=%s role=%s channel=%s%s' % (alias, p['me'], p['other'], p['role'], p['channel'],
                                                         ' (own)' if p['own_channel'] else ''))
        if p['error']:
            out('    cannot read the mailbox: %s (failed cycles in a row: %s)' % (clean_text(p['error'], 100),
                                                                                  p['fetch_fails']))
        for name, pr in sorted(p['projects'].items()):
            ws = ', '.join('waiter pid %s%s' % (w['pid'], ' (%s)' % w['owner'] if w['owner'] else '')
                           for w in pr['waiters']) or 'no waiter'
            out('    %-26s unread %-3d %s%s%s' % (name, pr['unread'], ws,
                                                  '' if pr['status'] == 'active' else ' [%s]' % pr['status'],
                                                  ' [duties %d]' % pr['duties'] if pr['duties'] else ''))
        lv = 'a session is listening' if p['listener']['listening'] else (
            'a session was woken a moment ago' if p['listener']['attending'] else 'no session is listening')
        out('    events: %d unacknowledged | %s | notified %d time(s) in 24 h%s' % (
            p['unacked_count'], lv, p['sent_24h'],
            ' | %d commit(s) not pushed' % p['ahead'] if p['ahead'] else ''))
        for e in p['unacked']:
            out('      #%s %s %s (%s)' % (e['seq'], e['event'], e.get('project') or '', e.get('at')))
    return 0


# ------------------------------------------------------------------------------------------------ parser

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog='pigeon sentinel', description='The sentinel: watches the mailboxes.')
    sp = p.add_subparsers(dest='cmd')

    e = sp.add_parser('ensure', help='start the resident sentinel if none runs')
    e.add_argument('--quiet', action='store_true', help='say nothing when all is well')
    e.add_argument('--announce', action='store_true', help='send a one-line message through the notification channel')
    e.add_argument('--poll', type=poll_arg, help='seconds between rounds (default 60; for trying things out)')
    sp.add_parser('stop', help='stop the resident sentinel')
    d = sp.add_parser('daemon', help='run the sentinel in the foreground (what `ensure` starts)')
    d.add_argument('--poll', type=poll_arg, help='seconds between rounds (default 60)')
    d.add_argument('--max-cycles', type=int, default=0, help='stop after this many rounds (default: never)')
    d.add_argument('--no-fetch', action='store_true', help='do not fetch from the remotes (for trying things out)')
    o = sp.add_parser('once', help='one evaluation without a resident sentinel (no notifications)')
    o.add_argument('--peer', help='only this mailbox')
    o.add_argument('--no-fetch', action='store_true', help='do not fetch from the remotes')

    st = sp.add_parser('status', help='what the sentinel sees')
    st.add_argument('--peer', help='only this mailbox')
    st.add_argument('--json', action='store_true', help='machine-readable output')
    w = sp.add_parser('wait', help='block until there are events to handle (run it in the background)')
    w.add_argument('--peer', help='only this mailbox')
    w.add_argument('--max-seconds', type=float, default=0,
                   help='give up after this long (default: wait until there is an event)')
    w.add_argument('--no-ensure', action='store_true', help='do not start the sentinel when none is alive')
    ev = sp.add_parser('events', help='list events (default: those not acknowledged)')
    ev.add_argument('--peer', help='only this mailbox')
    ev.add_argument('--all', action='store_true', help='the last 50, acknowledged ones included')
    ev.add_argument('--json', action='store_true', help='machine-readable output')
    ak = sp.add_parser('ack', help='acknowledge handled events')
    ak.add_argument('seqs', nargs='*', help='event numbers, or <peer>#<number>')
    ak.add_argument('--peer', help='the mailbox the numbers belong to (not needed for <peer>#<number>)')
    ak.add_argument('--all', action='store_true', help='acknowledge every open event')
    rg = sp.add_parser('registry', help='per-project status, duties and notes')
    rg.add_argument('--peer', help='only this mailbox')
    rgs = rg.add_subparsers(dest='reg_cmd')
    rs = rgs.add_parser('show', help='print the registry (the default)')
    rs.add_argument('--peer', help='only this mailbox')
    rt = rgs.add_parser('set', help='change one project: its status, duties, note, whether it is watched')
    rt.add_argument('target', help='<peer>/<project>')
    rt.add_argument('--peer', help='the mailbox, when the target is only a project name')
    rt.add_argument('--status', choices=('active', 'archived'),
                    help='archived = the project is finished; the sentinel stops reminding about it')
    rt.add_argument('--duty', action='append',
                    help='an open duty (repeatable); the project is then expected to be watched')
    rt.add_argument('--clear-duties', action='store_true', help='remove all open duties of the project')
    rt.add_argument('--note', help='a free-text note, shown by `registry show`')
    g = rt.add_mutually_exclusive_group()
    g.add_argument('--watch', dest='watch', action='store_true', default=None,
                   help='somebody is supposed to be waiting on this project')
    g.add_argument('--no-watch', dest='watch', action='store_false',
                   help='nobody needs to be waiting on this project')
    tn = sp.add_parser('test-notify', help='send a test message through the notification channel')
    tn.add_argument('--peer', help='use this mailbox\'s own channel')
    return p


NEEDS_UNSCOPED = ('ensure', 'stop', 'daemon', 'once')
COMMANDS = {'ensure': cmd_ensure, 'stop': cmd_stop, 'daemon': cmd_daemon, 'once': cmd_once, 'status': cmd_status,
            'wait': cmd_wait, 'events': cmd_events, 'ack': cmd_ack, 'registry': cmd_registry,
            'test-notify': cmd_test_notify}


def main(argv: Optional[List[str]] = None, home: Optional[str] = None, scope: Optional[str] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv or argv[0] in ('-h', '--help'):
        parser.print_help()
        return 0 if argv else 2
    try:
        a = parser.parse_args(argv)
        if not a.cmd:
            parser.print_help()
            return 2
        try:
            cfg = load_config(pigeon_home(home), scope=scope)
            S = Settings.from_config(cfg.sentinel)
        except PigeonError:
            if a.cmd != 'stop':                  # stopping needs no settings: a broken file must not keep it running
                raise
            cfg = Config(home=pigeon_home(home))
            cfg.scope = effective_scope(scope, os.environ.get('PIGEON_SCOPE', ''))
            S = Settings.from_config({})
        if cfg.scope and a.cmd in NEEDS_UNSCOPED:
            raise PigeonError('this session is scoped to %s: `%s` manages the sentinel of the whole home and needs an '
                              'unscoped shell' % (', '.join(cfg.scope), a.cmd), code=4)
        if not cfg.peers and a.cmd != 'stop':
            raise PigeonError('no peers configured yet (run `pigeon join` or `pigeon create` first)')
        if getattr(a, 'peer', None):
            cfg.peer(a.peer)
        if a.cmd == 'registry' and not a.reg_cmd:
            a.reg_cmd, a.target = 'show', None
        return COMMANDS[a.cmd](cfg, S, a) or 0
    except PigeonError as ex:
        err('pigeon sentinel: %s' % ex)
        return ex.code
    except KeyboardInterrupt:
        return 130
