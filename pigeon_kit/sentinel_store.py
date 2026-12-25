"""What the sentinel keeps on disk.

Per peer, in <peer state dir>/sentinel/ (so that removing one collaboration removes everything about it):
    events.jsonl  cursor.json     the event stream and what has been acknowledged (at-least-once delivery)
    state.json                    de-duplication state of the rules
    registry.json                 per project: status, duties, note (the operator's) + last owner, last waiter (ours)
    daemon_state.json             which events were already notified, and when (budgets are per peer)

For the whole home, in <home>/sentinel/:
    daemon.lock  heartbeat.json  daemon.log   the one evaluator and whether it makes progress
    waiters/     one file per running `pigeon wait` (it registers itself and refreshes `ts`)
    listeners/   one file per running `pigeon sentinel wait` (a session that handles events)
    disabled                                  when this file exists `ensure` starts nothing
"""
from __future__ import annotations

import datetime
import json
import math
import os
import socket
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import proc
from .config import Peer
from .sentinel_rules import Settings
from .util import FileLock, PigeonError, read_json, write_json

# the registry fields the sentinel writes itself; status / duties / note / watch / touched belong to the operator
SENTINEL_FIELDS = ('last_owner', 'last_waiter_seen', 'first_seen', 'adopted')

# how far ahead of this machine's clock a time written by another process may be and still count as "just now" (the
# clocks of machines that share a home differ a little); anything further ahead cannot be right
CLOCK_SLACK_S = 120.0


def this_host() -> str:
    """The machine's short name; `PIGEON_HOST` overrides it (several machines sharing one home need distinct names)."""
    return os.environ.get('PIGEON_HOST') or socket.gethostname().split('.')[0] or 'localhost'


def stamp_age(now: float, ts: Any) -> float:
    """Seconds since `ts`, a time some process wrote down: never negative. A stamp that is not a number, or lies further
    ahead than CLOCK_SLACK_S, counts as infinitely old: the clock was set back since it was written, so it says nothing
    about the present. Grace periods, reminders and redelivery are then not postponed by the size of the jump, and a
    heartbeat from the future is not fresh."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
        return math.inf
    age = now - ts
    return math.inf if age < -CLOCK_SLACK_S else max(age, 0.0)


def home_dir(home: Any) -> Path:
    return Path(home) / 'sentinel'


def peer_dir(peer: Peer) -> Path:
    return peer.state_dir / 'sentinel'


# ------------------------------------------------------------------------------------------------- events

class LostLock(Exception):
    """This process is not the sentinel any more: daemon.lock names somebody else. What it has not written yet must not
    be written (two sentinels on one state would report everything twice and number the events from one counter)."""


class _Reclaimed(Exception):
    """The lock a section runs under was taken away from it (judged abandoned): what the section read is out of date."""


def _holder_gone(pid: Any, start: Any) -> bool:
    """Is the process that wrote a lock certainly not there any more? False when that cannot be told."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if not proc.pid_exists(pid):
        return True
    if start:
        now_start = proc.linux_starttime(pid)
        return now_start is not None and now_start != start            # the pid belongs to another process by now
    return False


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


class _OwnedLock:
    """events.lock: a lock file that knows who holds it, for the sections that read a file, change it and write it back
    (appending events, acknowledging, compacting). `util.FileLock` calls a lock abandoned when it is older than a limit,
    whoever holds it, and its holder removes the file when it is done, whoever's file that is by then: a holder that was
    only slow (a stalled disk, a suspended process) lost its lock without knowing, went on writing, and then removed the
    lock of the one that had been let in. Here
      * the file says who wrote it (a token, the pid and host, the start time of the process);
      * on this machine a lock is abandoned the moment its process is gone and never while the process lives (apart from
        HARD_STALE_S, so long that the process must be stuck); a lock of another machine, which cannot be looked at,
        is abandoned when it is older than `stale_s` (every `verify` renews it);
      * an abandoned lock is moved aside and looked at: if what was moved is not what was judged (somebody else took the
        lock in between), it is put back;
      * the holder calls `verify()` right before every write and is told (`_Reclaimed`) when the lock is no longer its
        own: it starts again from the read instead of writing what is out of date;
      * the file is removed at the end only if it is still the holder's own."""
    HARD_STALE_S = 600.0

    def __init__(self, path: Any, timeout: float, stale_s: float):
        self.path, self.timeout, self.stale_s = Path(path), timeout, stale_s
        self.token = ''

    @staticmethod
    def _parse(text: str) -> Optional[Dict[str, Any]]:
        try:
            rec = json.loads(text)
        except ValueError:
            return None
        return rec if isinstance(rec, dict) else None

    def _read(self) -> Optional[Dict[str, Any]]:
        return self._parse(self.path.read_text(encoding='utf-8', errors='replace'))        # an OSError is the caller's

    def __enter__(self) -> '_OwnedLock':
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        deadline = time.monotonic() + self.timeout
        while True:
            self.token = os.urandom(8).hex()
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if self._take_away_if_abandoned():
                    continue
                if time.monotonic() > deadline:
                    raise PigeonError('the event log is in use (%s): try again in a moment' % self.path)
                time.sleep(0.05)
                continue
            try:
                os.write(fd, json.dumps({'token': self.token, 'pid': os.getpid(), 'host': this_host(),
                                         'start': proc.linux_starttime(os.getpid())}).encode('utf-8'))
            except OSError:
                _unlink(self.path)
                raise
            finally:
                os.close(fd)
            return self

    def _take_away_if_abandoned(self) -> bool:
        """True when there is no lock to wait for (it was released, or it was abandoned and has been moved away)."""
        try:
            st = self.path.stat()
            text = self.path.read_text(encoding='utf-8', errors='replace')
        except FileNotFoundError:
            return True
        except OSError:
            return False
        rec = self._parse(text)
        age = time.time() - st.st_mtime
        if rec is not None and rec.get('host') == this_host():
            abandoned = _holder_gone(rec.get('pid'), rec.get('start')) or age > self.HARD_STALE_S
        else:                                  # another machine, or a lock without a record (the format of older kits)
            abandoned = age > self.stale_s
        if not abandoned:
            return False
        grave = self.path.with_name('%s.gone.%s' % (self.path.name, self.token))
        try:
            os.rename(str(self.path), str(grave))
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            moved = grave.read_text(encoding='utf-8', errors='replace')
        except OSError:
            moved = None
        if moved == text:
            _unlink(grave)
            return True
        try:                                   # not the lock that was judged: somebody took it in the meantime, put it back
            os.link(str(grave), str(self.path))
        except OSError:                        # taken again already: its holder finds out in `verify`
            pass
        _unlink(grave)
        return False

    def verify(self) -> None:
        """Raise _Reclaimed unless the lock file is still this section's own. A lock that is still held is renewed."""
        try:
            rec = self._read()
        except OSError:
            raise _Reclaimed()
        if rec is None or rec.get('token') != self.token:
            raise _Reclaimed()
        try:
            os.utime(str(self.path))
        except OSError:
            pass

    def __exit__(self, *exc: Any) -> None:
        try:
            rec = self._read()
            if rec is not None and rec.get('token') == self.token:
                self.path.unlink()
        except OSError:
            pass


class EventLog:
    """Append-only event stream with a durable acknowledged cursor. Events are acknowledged one by one (the sentinel
    acknowledges the ones whose cause has gone; a session acknowledges what it handled), so the cursor is a
    contiguous number plus the acknowledged sequence numbers beyond it.

    Appending, acknowledging and compacting all change the files by read-modify-write, and several processes do so
    (the sentinel, every session that acknowledges): they take `events.lock` first, so that two acknowledgements made at
    the same moment are both kept and two writers never hand out the same sequence number. A section checks the lock
    is still its own right before it writes (`_OwnedLock`) and starts again from the read when it is not. Reading needs
    no lock, and an events file that cannot be read is an error, never an empty stream (the next event would be
    numbered 1 again)."""
    MAX_BYTES = 512 * 1024
    KEEP_TAIL = 200                       # acknowledged events kept for `events --all`
    LOCK_WAIT_S = 15.0
    LOCK_STALE_S = 60.0                   # a lock of another machine this old was left by a crash (a section takes ms)
    TRIES = 3                             # sections started again after the lock was taken away from them

    def __init__(self, d: Path):
        self.path = Path(d) / 'events.jsonl'
        self.cursor_path = Path(d) / 'cursor.json'
        self.lock_path = Path(d) / 'events.lock'

    def _lock(self) -> '_OwnedLock':
        return _OwnedLock(self.lock_path, timeout=self.LOCK_WAIT_S, stale_s=self.LOCK_STALE_S)

    def _section(self, body: Callable[['_OwnedLock'], Any]) -> Any:
        """Run `body(lock)` under the lock; again from the start when the lock was taken away from it meanwhile."""
        for _ in range(self.TRIES):
            with self._lock() as lk:
                try:
                    return body(lk)
                except _Reclaimed:
                    continue
        raise PigeonError('the event log lock (%s) was taken away again and again: try again in a moment' % self.lock_path)

    def read(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        try:
            with open(str(self.path), encoding='utf-8', errors='replace') as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict) and isinstance(e.get('seq'), int):
                        out.append(e)
        except FileNotFoundError:
            pass
        except OSError as ex:
            raise PigeonError('cannot read the events (%s): %s' % (self.path, ex.strerror or type(ex).__name__))
        return out

    def _cursor(self) -> Tuple[int, Set[int], int]:
        """What was acknowledged. A file with anything else in it counts as nothing acknowledged: the events come again."""
        try:
            data = self.cursor_path.read_bytes()
        except FileNotFoundError:
            data = b''
        except OSError as ex:
            raise PigeonError('cannot read the acknowledgements (%s): %s' % (self.cursor_path,
                                                                             ex.strerror or type(ex).__name__))
        try:
            c = json.loads(data.decode('utf-8'))
        except ValueError:                                     # also what is not text at all
            c = {}
        if not isinstance(c, dict):
            c = {}
        acked, last = (c.get(k) if isinstance(c.get(k), int) else 0 for k in ('acked', 'last'))
        extra = c.get('extra') if isinstance(c.get('extra'), list) else []
        return acked, {x for x in extra if isinstance(x, int) and x > acked}, last

    def _write(self, acked: int, extra: Set[int], last: int) -> None:
        write_json(self.cursor_path, {'acked': acked, 'extra': sorted(extra), 'last': last, 'ts': time.time()})

    def cursor(self) -> int:
        return self._cursor()[0]

    def last_seq(self) -> int:
        acked, _, last = self._cursor()
        return max([acked, last] + [e['seq'] for e in self.read()])

    def _ends_cleanly(self) -> bool:
        """False when the file ends in the middle of a line (a process died while it wrote one)."""
        try:
            with open(str(self.path), 'rb') as f:
                f.seek(0, os.SEEK_END)
                if f.tell() == 0:
                    return True
                f.seek(-1, os.SEEK_END)
                return f.read(1) == b'\n'
        except OSError:
            return True

    def append(self, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not events:
            return []
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

        def body(lk: '_OwnedLock') -> List[Dict[str, Any]]:
            seq = self.last_seq()
            out = []
            torn = not self._ends_cleanly()
            tenure_check()
            lk.verify()                       # the numbers below are only good while nobody else was let in
            with open(str(self.path), 'a', encoding='utf-8') as f:
                if torn:
                    f.write('\n')            # end the half line: glued to it, the next event would be dropped with it
                for e in events:
                    seq += 1
                    e = dict(e, seq=seq)
                    f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + '\n')
                    out.append(e)
                f.flush()
                os.fsync(f.fileno())
            return out
        return self._section(body)

    def ack(self, seqs: Iterable[int]) -> int:
        seqs = list(seqs)

        def body(lk: '_OwnedLock') -> int:
            acked, extra, last = self._cursor()
            extra |= {s for s in seqs if isinstance(s, int) and s > acked}
            while acked + 1 in extra:
                acked += 1
                extra.discard(acked)
            tenure_check()
            lk.verify()
            self._write(acked, extra, max(last, acked))
            return acked
        return self._section(body)

    def ack_all(self) -> List[Dict[str, Any]]:
        """Acknowledge what is open now; returns those events."""
        evs = self.unacked()
        self.ack(e['seq'] for e in evs)
        return evs

    def unacked(self) -> List[Dict[str, Any]]:
        acked, extra, _ = self._cursor()
        return [e for e in self.read() if e['seq'] > acked and e['seq'] not in extra]

    def compact(self) -> None:
        """Keep the file small: drop acknowledged events but the most recent ones. Sequence numbers never repeat."""
        try:
            if self.path.stat().st_size <= self.MAX_BYTES:
                return
        except OSError:
            return

        def body(lk: '_OwnedLock') -> None:      # the cursor is read and written back: an acknowledgement in between is not lost
            evs = self.read()
            acked, extra, last = self._cursor()
            keep_from = max(e['seq'] for e in evs) - self.KEEP_TAIL if evs else 0
            keep = [e for e in evs if e['seq'] > keep_from or (e['seq'] > acked and e['seq'] not in extra)]
            tmp = self.path.with_name(self.path.name + '.tmp')
            try:
                with open(str(tmp), 'w', encoding='utf-8') as f:
                    for e in keep:
                        f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + '\n')
                tenure_check()
                lk.verify()
                os.replace(str(tmp), str(self.path))
            except BaseException:
                _unlink(tmp)                     # a section that is given up (lock lost, taken away) leaves nothing behind
                raise
            lk.verify()
            self._write(acked, extra, max([last, acked] + [e['seq'] for e in evs]))
        self._section(body)


# ---------------------------------------------------------------------------------- registry and state

def load_registry(peer: Peer) -> Dict[str, Any]:
    reg = read_json(peer_dir(peer) / 'registry.json', {})
    if not isinstance(reg, dict):
        reg = {}
    if not isinstance(reg.get('projects'), dict):
        reg['projects'] = {}
    return reg


def save_registry(peer: Peer, reg: Dict[str, Any]) -> None:
    """Write the registry without clobbering what an operator changed with `registry set` while the sentinel was
    evaluating: re-read the file under a lock, take over only the sentinel's own fields and newly found projects, and
    keep the disk's status / duties / note. `reg` is refreshed from the result."""
    d = peer_dir(peer)
    with FileLock(d / 'registry.lock'):
        disk = load_registry(peer)
        dp = disk['projects']
        for name, r in (reg.get('projects') or {}).items():
            cur = dp.get(name)
            if not isinstance(cur, dict):
                dp[name] = r
                continue
            for k in SENTINEL_FIELDS:
                if k in r:
                    cur[k] = r[k]
        tenure_check()
        write_json(d / 'registry.json', disk)
        reg['projects'] = dp


def edit_registry(peer: Peer, project: str, **changes: Any) -> Dict[str, Any]:
    """Operator edits (`registry set`): status, duties (list), note, watch; marks the project as touched."""
    d = peer_dir(peer)
    with FileLock(d / 'registry.lock'):
        reg = load_registry(peer)
        r = reg['projects'].setdefault(project, {'status': 'active', 'duties': [], 'note': '',
                                                 'first_seen': time.time()})
        for k, v in changes.items():
            if v is not None:
                r[k] = v
        r['touched'] = True
        write_json(d / 'registry.json', reg)
        return r


def load_state(peer: Peer) -> Dict[str, Any]:
    st = read_json(peer_dir(peer) / 'state.json', {})
    return st if isinstance(st, dict) else {}


def save_state(peer: Peer, st: Dict[str, Any]) -> None:
    tenure_check()
    write_json(peer_dir(peer) / 'state.json', st)


def dstate_load(peer: Peer) -> Dict[str, Any]:
    d = read_json(peer_dir(peer) / 'daemon_state.json', {})
    if not isinstance(d, dict):
        d = {}
    if not isinstance(d.get('notified'), dict):
        d['notified'] = {}
    if not isinstance(d.get('sent'), list):
        d['sent'] = []
    return d


def dstate_save(peer: Peer, d: Dict[str, Any]) -> None:
    tenure_check()
    write_json(peer_dir(peer) / 'daemon_state.json', d)


def gstate_load(home: Any) -> Dict[str, Any]:
    d = read_json(home_dir(home) / 'daemon_state.json', {})
    if not isinstance(d, dict):
        d = {}
    if not isinstance(d.get('sent'), list):
        d['sent'] = []
    return d


def gstate_save(home: Any, d: Dict[str, Any]) -> None:
    tenure_check()
    write_json(home_dir(home) / 'daemon_state.json', d)


def dlog(home: Any, msg: str) -> None:
    try:
        d = home_dir(home)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        p = d / 'daemon.log'
        if p.exists() and p.stat().st_size > 512 * 1024:
            os.replace(str(p), str(d / 'daemon.log.1'))
        with open(str(p), 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (datetime.datetime.now().strftime('%m-%d %H:%M:%S'), msg))
    except OSError:
        pass


# ----------------------------------------------------------------------------- the daemon: lock, heartbeat

def write_heartbeat(home: Any, **kw: Any) -> None:
    write_json(home_dir(home) / 'heartbeat.json', dict(kw, ts=time.time(), pid=os.getpid(), host=this_host()))


def evaluator_state(home: Any, S: Settings, table: Dict[int, proc.Proc], now: float) -> Dict[str, Any]:
    """Who holds daemon.lock and whether it makes progress. On the machine that started it the process table is the
    truth; for a daemon on another machine (a shared home) only its own words can tell: its heartbeat, and until the
    first one is written the moment it took the lock (a sentinel that has just started is alive, not dead). A time that
    lies in the future (the clock was set back) is no word at all."""
    hd = home_dir(home)
    lock = read_json(hd / 'daemon.lock', None)
    hb = read_json(hd / 'heartbeat.json', None)
    holder = lock if isinstance(lock, dict) else None
    host = holder.get('host') if holder else None
    local = bool(holder) and host == this_host()
    fresh_limit = S.poll * 3 + 120
    mine = holder is not None and isinstance(hb, dict) and hb.get('pid') == holder.get('pid') \
        and hb.get('host') == host
    beat = stamp_age(now, hb.get('ts') if mine else None)
    age = beat if math.isfinite(beat) else None
    if holder is None:
        alive = False
    elif local:
        alive = proc.is_alive(table, holder.get('pid'), holder.get('start'))
    else:
        alive = min(beat, stamp_age(now, holder.get('since'))) < fresh_limit
    return {'alive': alive, 'local': local, 'pid': holder.get('pid') if alive else None,
            'host': host if alive else None, 'age': age, 'fresh': bool(alive and age is not None and age < fresh_limit),
            'since': holder.get('since') if alive else None, 'version': (hb or {}).get('version') if mine else None}


GUARDED_PS_S = 10.0                 # the process table is read inside the guard: a `ps` that hangs must not hold it long
_HELD: Dict[str, str] = {}          # daemon.lock -> the token of the lock this process wrote there
_TENURE: Optional[Tuple[Any, Settings]] = None      # (home, settings) while this process is the sentinel, else None


def _lock_file(home: Any) -> Path:
    return home_dir(home) / 'daemon.lock'


def _guard(home: Any) -> FileLock:
    """The critical section of everything that reads and then writes daemon.lock, heartbeat included."""
    return FileLock(home_dir(home) / 'daemon.lock.guard', timeout=15.0, stale_s=30.0)


def _busy(home: Any) -> PigeonError:
    return PigeonError('the sentinel lock is in use (%s): try again in a moment' % (home_dir(home) / 'daemon.lock.guard'))


def _is_mine(home: Any, rec: Any) -> bool:
    """Is `rec`, what daemon.lock says, the lock this process took? By the token it wrote there, else by pid and host."""
    if not isinstance(rec, dict) or rec.get('pid') != os.getpid() or rec.get('host') != this_host():
        return False
    token = _HELD.get(str(_lock_file(home)))
    return token is None or rec.get('token') == token


def _take_if_free(home: Any, S: Settings, table: Dict[int, proc.Proc]) -> Optional[Dict[str, Any]]:
    """With the guard held: None when this process now holds the lock (it is written unless somebody alive has it),
    else the info of the live holder."""
    es = evaluator_state(home, S, table, time.time())
    if es['alive']:
        return {'pid': es['pid'], 'host': es['host'], 'since': es['since']}
    token = os.urandom(8).hex()
    write_json(_lock_file(home), {'pid': os.getpid(), 'start': proc.self_start(table), 'host': this_host(),
                                  'since': time.time(), 'token': token})
    _HELD[str(_lock_file(home))] = token
    return None


def acquire_daemon_lock(home: Any, S: Settings, table: Optional[Dict[int, proc.Proc]] = None
                        ) -> Optional[Dict[str, Any]]:
    """None when this process now holds the lock, else the info of the live holder. Without a process table of the
    caller's, one is read inside the critical section: one that was read before it may be seconds old by the time the
    guard is had, and says nothing about a sentinel that started in between."""
    hd = home_dir(home)
    hd.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with _guard(home):
            return _take_if_free(home, S, table if table is not None else proc.snapshot(timeout=GUARDED_PS_S))
    except TimeoutError:
        raise _busy(home)


def hold_daemon_lock(home: Any, S: Settings) -> Optional[Dict[str, Any]]:
    """For the process that is the sentinel: None while it still holds daemon.lock (also when the file has vanished or
    its holder is dead: it is written again). Otherwise the live holder that has it now: this process must stop, two
    evaluators would report everything twice. That happens when the other machine of a shared home judged this one dead
    and took over."""
    if _is_mine(home, read_json(_lock_file(home), None)):
        return None
    return acquire_daemon_lock(home, S)


def beat_daemon(home: Any, S: Settings, **kw: Any) -> Optional[Dict[str, Any]]:
    """The heartbeat of the resident sentinel. Checking that it still holds daemon.lock and writing heartbeat.json are
    one critical section (the guard that taking the lock needs): a sentinel that took over in between cannot have its
    heartbeat overwritten by the one it replaced. None: written. Otherwise the live holder that has the lock now, and
    nothing is written. A lock that has vanished, or whose holder is dead, is taken again. When the guard cannot be had
    (PigeonError), or the heartbeat cannot be written (OSError), nothing is written either."""
    try:
        with _guard(home):
            if not _is_mine(home, read_json(_lock_file(home), None)):
                holder = _take_if_free(home, S, proc.snapshot(timeout=GUARDED_PS_S))
                if holder is not None:
                    return holder
            write_heartbeat(home, **kw)
            return None
    except TimeoutError:
        raise _busy(home)


def release_daemon_lock(home: Any) -> None:
    """Remove daemon.lock when it is this process's own. In the critical section, and the owner is looked at again right
    before the unlink: a sentinel of another machine that took over a moment ago has its lock, not this one's."""
    p = _lock_file(home)
    try:
        with _guard(home):
            if _is_mine(home, read_json(p, None)):
                try:
                    p.unlink()
                except OSError:
                    pass
    except (TimeoutError, OSError):
        pass                    # no guard: the lock stays, and once this process is gone it counts as dead for everybody
    finally:
        _HELD.pop(str(p), None)


def hold_tenure(home: Any, S: Settings) -> None:
    """From here on this process is the sentinel (or `once`): every write of state checks that it still is."""
    global _TENURE
    _TENURE = (home, S)


def drop_tenure() -> None:
    global _TENURE
    _TENURE = None


def tenure_check() -> None:
    """Called right before the sentinel writes events, state or a registry: LostLock when daemon.lock is somebody
    else's now. The heartbeat finds that out at least every 15 s, but a round writes between two heartbeats, and what
    a sentinel that has been replaced writes then is what two sentinels would write twice. A lock that has vanished,
    or whose holder is dead, is taken again (that is no loss). Does nothing in a process that is not the sentinel."""
    t = _TENURE
    if t is None:
        return
    home, S = t
    if _is_mine(home, read_json(_lock_file(home), None)):
        return
    holder = hold_daemon_lock(home, S)
    if holder is not None:
        raise LostLock('daemon.lock is held by pid %s on %s now' % (holder.get('pid'), holder.get('host')))


# --------------------------------------------------------------------------- waiters and listeners

def _regs_dir(home: Any, kind: str) -> Path:
    return home_dir(home) / kind


def _reg_name() -> str:
    return '%s-%d.json' % (''.join(c for c in this_host() if c.isalnum() or c in '-_.') or 'host', os.getpid())


class Registration:
    """A process that announces itself (a waiter or a listener) and refreshes the announcement while it lives."""

    def __init__(self, path: Path, rec: Dict[str, Any]):
        self.path, self.rec = path, rec

    def touch(self, **extra: Any) -> None:
        self.rec.update(extra)
        self.rec['ts'] = time.time()
        try:
            write_json(self.path, self.rec)
        except OSError:
            pass

    def remove(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def _owner_fields(info: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not info:
        return None
    return {k: info.get(k) for k in ('pid', 'procStart', 'sessionId', 'hostSessionId', 'name', 'cwd')}


def register(home: Any, kind: str, sessions_dir: Optional[Path], **fields: Any) -> Optional[Registration]:
    """kind: 'waiters' or 'listeners'. Returns None (and the caller carries on) when the home is not writable."""
    try:
        table = proc.snapshot()
        pid = os.getpid()
        rec = dict(fields, pid=pid, start=proc.self_start(table), host=this_host(), since=time.time(),
                   owner=_owner_fields(proc.owner_of(sessions_dir, table, pid)))
        reg = Registration(_regs_dir(home, kind) / _reg_name(), rec)
        reg.touch()
        return reg
    except OSError:
        return None


def _live_regs(home: Any, kind: str, S: Settings, table: Dict[int, proc.Proc], now: float,
               fresh_s: float) -> List[Dict[str, Any]]:
    out = []
    d = _regs_dir(home, kind)
    try:
        files = sorted(d.iterdir())
    except OSError:
        return out
    for f in files:
        rec = read_json(f, None)
        if not isinstance(rec, dict):
            continue
        if rec.get('host') == this_host():
            if proc.is_alive(table, rec.get('pid'), rec.get('start')):
                out.append(rec)
            elif table:
                try:
                    f.unlink()
                except OSError:
                    pass
        else:
            if stamp_age(now, rec.get('ts')) < fresh_s:
                out.append(rec)
    return out


def load_waiters(home: Any, S: Settings, table: Dict[int, proc.Proc], now: float) -> List[Dict[str, Any]]:
    """Live `pigeon wait` processes (other machines are trusted for 3 refresh intervals)."""
    return _live_regs(home, 'waiters', S, table, now, S.poll * 3 + 60)


def waiters_of(waiters: List[Dict[str, Any]], alias: str, S: Settings, table: Dict[int, proc.Proc]
               ) -> List[Dict[str, Any]]:
    """The waiters that cover `alias`: [{'projects': None | [names], 'owner': session info | None}]."""
    out = []
    for w in waiters:
        mine = [t for t in (w.get('targets') or []) if isinstance(t, list) and len(t) == 2 and t[0] == alias]
        if not mine:
            continue
        projects: Optional[List[str]] = None if any(t[1] is None for t in mine) else [t[1] for t in mine]
        owner = None
        o = w.get('owner')
        if isinstance(o, dict) and o.get('pid') is not None and w.get('host') == this_host():
            owner = proc.session_info(S.sessions_dir, table, int(o['pid'])) or dict(o, status=None)
        elif isinstance(o, dict):
            owner = dict(o, status=None)
        out.append({'pid': w.get('pid'), 'projects': projects, 'owner': owner})
    return out


def listener_view(home: Any, alias: str, S: Settings, table: Dict[int, proc.Proc], now: float) -> Dict[str, Any]:
    """Is a session that handles this peer's events listening (or was it woken a moment ago and is busy with them)?
    A listener that returned keeps its file for a while (`woken_at`): that is what "attending" is made of."""
    listening = woken = False
    owner = None
    d = _regs_dir(home, 'listeners')
    try:
        files = sorted(d.iterdir())
    except OSError:
        files = []
    for f in files:
        rec = read_json(f, None)
        if not isinstance(rec, dict):
            continue
        ts = rec.get('ts') if isinstance(rec.get('ts'), (int, float)) else 0
        if rec.get('host') == this_host():
            alive = proc.is_alive(table, rec.get('pid'), rec.get('start')) if table else now - ts < S.listener_fresh_s
        else:
            alive = stamp_age(now, ts) < S.listener_fresh_s
        # (`now` was taken a moment before this file was read: one renewed in between is ahead of it, and as fresh as can be)
        recent = stamp_age(now, rec.get('woken_at')) < S.woken_s
        if not alive and not recent and now - ts > max(S.woken_s, 3600.0) and rec.get('host') == this_host():
            try:
                f.unlink()                                  # an old file of a listener that is long gone
            except OSError:
                pass
            continue
        peers = rec.get('peers')
        if peers is not None and alias not in peers:
            continue
        if alive and not rec.get('done') and stamp_age(now, ts) < S.listener_fresh_s:
            listening = True
            owner = rec.get('owner') or owner
        if recent:
            woken = True
    return {'listening': listening, 'attending': listening or woken, 'owner': owner}


def owner_state(S: Settings, table: Dict[int, proc.Proc], rec: Dict[str, Any]
                ) -> Tuple[Optional[bool], Optional[Dict[str, Any]]]:
    """(alive, session info) of a project's last owner; alive is None when this machine cannot tell."""
    if rec.get('host') and rec['host'] != this_host():
        return None, None
    if S.sessions_dir is None or not table or rec.get('pid') is None:
        return None, None
    try:
        info = proc.session_info(S.sessions_dir, table, int(rec['pid']))
    except (TypeError, ValueError):
        return None, None
    if info and (not rec.get('sessionId') or info.get('sessionId') == rec.get('sessionId')):
        return True, info
    return False, None
