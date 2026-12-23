"""The sentinel's rules: pure functions that turn "what one mailbox and the process table look like right now" into
events. No io in here: the caller collects the snapshot and stores the events, so every rule is testable with a dict.

Vocabulary
  peer      one mailbox relationship (see config.py); every peer is evaluated on its own, with its own state
  waiter    a running `pigeon wait` (it registers itself, see sentinel_store.register_waiter)
  owner     the agent session that started a waiter (optional: without agent sessions there is simply no owner)
  expected  a project somebody is supposed to be waiting on: a waiter was seen there before, or the operator said so
            (`registry set --watch` / a duty). Only expected projects get the "nobody is waiting" ladders; every
            project gets the unread-letter ladder.

Events (kind -> what it means -> action it asks for)
  NEW            an unread letter and nobody is waiting on its project  -> forward_to_owner | ask_user
  STALE          an unread letter that stays unread (ladder S1..S3)      -> nudge_owner | ask_user | alert_user
  WAITER_DOWN    the waiter is gone but its owner session is alive       -> nudge_owner | alert_user
  OWNER_DOWN     the waiter and its owner session are gone               -> ask_user | alert_user
  NEW_PROJECT    a project appeared in the mailbox and nobody watches it -> ask_user
  CHANGED        files that can steer an agent differ from the baseline  -> show_diff_to_user
  FETCH_FAILING  the remote cannot be read (many cycles in a row)        -> alert_user
  UNPUSHED       a letter was committed here but never pushed            -> alert_user
  HISTORY        the remote's history was rewritten, or letters / attachments that already existed were changed
                 or deleted (the protocol only ever adds)                -> alert_user
"""
from __future__ import annotations

import dataclasses
import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .letters import letter_epoch
from .util import PigeonError, clean_text, fmt_local, safe

SAFE_PATH_RE = re.compile(r'[^A-Za-z0-9._\-/ ()]')
POLL_MAX_S = 86400.0                    # the longest pause between two rounds that is believed (a day, not "never")


def safe_path(s: Any, n: int = 120) -> str:
    """File paths that come from the other side, for the events a session reads: a strict character set, so the exact
    name survives (underscores included) while nothing that could pass for markup or an instruction gets through."""
    return SAFE_PATH_RE.sub('?', str(s))[:n]


NO_BASELINE_LINE = 'CHANGED (no baseline'               # what `mail.steering_changes` says when nothing was ever reviewed
UNREADABLE_RE = re.compile(r' \(cannot be read: .*\)$', re.S)


def changed_files(sig: List[Any]) -> Tuple[List[str], bool]:
    """(the files, whether no baseline was ever recorded) of a CHANGED event, from the report lines that
    `mail.steering_changes` makes: `CHANGED <path>`, `CHANGED <path> (removed)`, `CHANGED <path> (cannot be read: <why>)`
    and `CHANGED (no baseline recorded: ...)`, which is a remark and names no file. The files are bare paths (cleaned
    to the strict character set), followed by a fixed word when the file is gone or could not be read; what git said
    about the read error comes from outside and is not passed on."""
    files: List[str] = []
    no_baseline = False
    for x in sig:
        line = str(x)
        if line.startswith(NO_BASELINE_LINE):
            no_baseline = True
            continue
        path = line[8:] if line.startswith('CHANGED ') else line
        marker = ''
        m = UNREADABLE_RE.search(path)
        if m:
            path, marker = path[:m.start()], ' (cannot be read)'
        elif path.endswith(' (removed)'):
            path, marker = path[:-len(' (removed)')], ' (removed)'
        files.append(safe_path(path) + marker)
    return files, no_baseline


HUMAN_ACTIONS = ('ask_user', 'alert_user', 'show_diff_to_user')     # only a person can settle these

HINTS = {
    'forward_to_owner': 'Nobody is waiting on this project but its owner session is alive: message that session (project, '
                        'letter ids and paths only, never the letter text) and ask it to read the letters, run '
                        '`pigeon seen`, and re-arm `pigeon wait`.',
    'nudge_owner': 'Remind the owner session in one line: letters are unread or its `pigeon wait` is gone; handle them '
                   'and re-arm `pigeon wait`.',
    'ask_user': 'No session owns this project: tell the human (which peer and project, how many letters, since when, '
                'that nobody is watching) and ask who should take it. If the event has daemon_notified the sentinel '
                'already pushed it to them: do not push it again.',
    'alert_user': 'The human has to know. Tell them once; if the event has daemon_notified the sentinel already did.',
    'show_diff_to_user': 'Files that can steer an agent changed in the mailbox repository. Run `pigeon review-diff '
                         '<peer>`, show the human the diff, and run `pigeon accept <peer>` only after they agree.',
}

HISTORY_HINT = ('A person has to look before anybody sends on this mailbox. `pigeon peers` prints the clone path; '
                'in it `git reflog show refs/remotes/origin/main` lists the old and the new tip (the event has both as old/new), '
                '`git log --oneline <new>..<old>` lists the commits that were dropped, `git diff --stat <old> <new>` '
                'what differs, and a file that is no longer on the branch can still be read with '
                '`git show <old>:<path>`. Details: SECURITY.md, section 8. '
                'Tell the human once; `pigeon sentinel ack` only after they have decided.')

SUPPORTED_LANGS = ('zh-TW', 'en')


# ---------------------------------------------------------------------------------------------------- settings

@dataclasses.dataclass
class Settings:
    """Everything tunable, read from the `sentinel` object of config.json (all keys optional)."""
    poll: float = 60.0                  # seconds between evaluations
    fetch_timeout: float = 90.0         # one `git fetch` may take this long; peers are fetched in parallel
    fetch_fail_limit: int = 30          # consecutive failed cycles before FETCH_FAILING
    new_grace_min: float = 3.0          # a waiter that just ended on a new letter is normally back within minutes
    stale: Tuple[float, ...] = (30, 120, 1440)                       # minutes unread: S1 nudge, S2 alert, S3 alert
    waiter: Tuple[float, ...] = (15, 60)                             # minutes without a waiter, owner alive: W1, W2
    owner: Tuple[float, ...] = (5, 60, 1440, 2880, 4320, 5760, 7200, 8640, 10080)    # owner gone: O1, then daily
    unpushed: Tuple[float, ...] = (10, 120)                          # minutes a committed letter stays unpushed
    # seconds an event may stay unacknowledged before the human is told
    grace_attending_human: float = 300.0     # a session is listening / events only the human can settle
    grace_attending_window: float = 900.0    # a session is listening / events a session could settle
    grace_away_human: float = 120.0          # nobody is listening
    grace_away_window: float = 300.0
    remind_s: float = 6 * 3600.0
    remind_max: int = 2                      # reminders after the first message (so at most 3 messages per event)
    notify_fail_max: int = 5                 # after this many failed tries in a row an event waits `remind_s` for the next
    rate_hour: int = 4                       # messages per peer
    rate_day: int = 12
    rate_hour_total: int = 12                # messages over all peers (keeps a bad day from flooding the human)
    rate_day_total: int = 40
    listener_fresh_s: float = 60.0           # a `sentinel wait` that wrote its file this recently is "listening"
    woken_s: float = 600.0                   # after a wait returned with events the session counts as attending
    listen_poll_s: float = 10.0
    wait_down_s: float = 180.0               # `sentinel wait` gives up when no sentinel is alive for this long
    redeliver_s: float = 900.0               # a listener is handed the same unacknowledged event again after this long
    ensure_wait_s: float = 20.0
    sessions_dir: Optional[Path] = None      # where agent sessions register themselves (None: no owner information)

    @staticmethod
    def from_config(raw: Optional[Dict[str, Any]], env: Optional[Dict[str, str]] = None) -> 'Settings':
        raw = dict(raw or {})
        env = os.environ if env is None else env
        s = Settings()
        fields = {f.name: f for f in dataclasses.fields(Settings)}
        unknown = sorted(set(raw) - set(fields))
        if unknown:
            raise PigeonError('config "sentinel": unknown key(s) %s (known: %s)' % (', '.join(unknown),
                                                                               ', '.join(sorted(fields))))
        for k, v in raw.items():
            if k == 'sessions_dir':
                continue
            cur = getattr(s, k)
            try:
                if isinstance(cur, tuple):
                    if not isinstance(v, (list, tuple)) or not v:
                        raise ValueError('a non-empty list of minutes')
                    vals = tuple(float(x) for x in v)
                    if not all(math.isfinite(x) for x in vals):      # NaN passes every comparison below
                        raise ValueError('finite numbers (not NaN or infinity)')
                    if any(x <= 0 for x in vals) or list(vals) != sorted(vals):
                        raise ValueError('positive numbers in ascending order')
                    setattr(s, k, vals)
                elif isinstance(cur, bool):
                    raise ValueError('unsupported')
                elif isinstance(cur, int):
                    n = int(v)
                    if n < 0:
                        raise ValueError('a number >= 0')
                    setattr(s, k, n)
                else:
                    x = float(v)
                    if not math.isfinite(x):                         # NaN passes `<= 0`; an infinite wait never ends
                        raise ValueError('a finite number (not NaN or infinity)')
                    if x <= 0:
                        raise ValueError('a positive number')
                    if k == 'poll' and x > POLL_MAX_S:       # the wait of a round is made of this: huge values overflow
                        raise ValueError('a positive number of seconds, at most %d (a day)' % POLL_MAX_S)
                    setattr(s, k, x)
            except (TypeError, ValueError, OverflowError) as e:
                raise PigeonError('config "sentinel.%s" must be %s (got %r)' % (k, str(e) or 'valid', v))
        sd = env.get('PIGEON_SESSIONS_DIR') or env.get('CLAUDE_SESSIONS_DIR') or raw.get('sessions_dir')
        if sd is None:
            guess = Path(os.path.expanduser('~/.claude/sessions'))
            s.sessions_dir = guess if guess.is_dir() else None
        elif str(sd).lower() in ('', 'none', 'off', 'false'):
            s.sessions_dir = None
        else:
            s.sessions_dir = Path(os.path.expanduser(str(sd)))
        return s


# ----------------------------------------------------------------------------------------------------- events

def mk_event(kind: str, now: float, action: str, peer: str, key: str, **kw: Any) -> Dict[str, Any]:
    e: Dict[str, Any] = {'event': kind, 'peer': peer, 'ts': round(now, 1), 'at': fmt_local(now), 'action': action,
                         'key': key, 'hint': HINTS[action]}
    e.update({k: v for k, v in kw.items() if v is not None})
    return e


def owner_record(info: Dict[str, Any], now: float, host: str) -> Dict[str, Any]:
    rec = {k: info.get(k) for k in ('pid', 'procStart', 'sessionId', 'hostSessionId', 'name', 'cwd')}
    rec['seen_at'] = now
    rec['host'] = host
    return rec


def owner_summary(info: Optional[Dict[str, Any]], status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not info:
        return None
    return {'name': info.get('name'), 'sessionId': info.get('sessionId'),
            'status': status if status is not None else info.get('status'), 'cwd': info.get('cwd')}


def covers(waiter: Dict[str, Any], project: str) -> bool:
    ps = waiter.get('projects')
    return ps is None or project in ps


def evaluate(alias: str, tz: Any, S: Settings, snap: Dict[str, Any], reg: Dict[str, Any], st: Dict[str, Any],
             now: float, observe_start: float, host: str = '') -> List[Dict[str, Any]]:
    """Apply the rules to one peer. Mutates `reg` (the sentinel's own fields) and `st`; returns the new events.

    snap = {'fetch_ok': True|False|None, 'error': str|None, 'projects': {name: {'unread': [ids]}} | None,
            'waiters_known': bool, 'waiters': [{'projects': None|[names], 'owner': dict|None}],
            'owners': {project: {'alive': True|False|None, 'status': ..., 'info': ...}},
            'changed': [lines] | None, 'sha': str | None, 'ahead': int | None,
            'history': {'what': 'rewritten' | 'modified' | 'deleted', 'paths': [...], 'old': sha, 'new': sha} | None}
    """
    events: List[Dict[str, Any]] = []
    regp = reg.setdefault('projects', {})
    letters = st.setdefault('letters', {})
    outages = st.setdefault('outages', {})
    projects = snap.get('projects')

    def ev(kind: str, action: str, key: str, **kw: Any) -> None:
        events.append(mk_event(kind, now, action, alias, key, **kw))

    # --- can we see the remote at all
    if snap.get('fetch_ok') is True and projects is not None:
        st['fetch_fails'] = 0
        st.pop('fetch_failing_reported', None)
    elif snap.get('fetch_ok') is False or (projects is None and snap.get('error')):
        st['fetch_fails'] = st.get('fetch_fails', 0) + 1
        if st['fetch_fails'] >= S.fetch_fail_limit and not st.get('fetch_failing_reported'):
            st['fetch_failing_reported'] = True
            ev('FETCH_FAILING', 'alert_user', 'FETCH', fails=st['fetch_fails'],
               cause=clean_text(snap.get('error'), 120) if snap.get('error') else None)

    # --- files that can steer an agent differ from the reviewed baseline
    if snap.get('changed') is not None:
        sig = sorted(snap['changed'])
        if sig != st.get('changed_reported', []):
            st['changed_reported'] = sig
            if sig:
                files, no_baseline = changed_files(sig[:10])
                ev('CHANGED', 'show_diff_to_user', 'CHANGED', files=files, no_baseline=True if no_baseline else None)

    # --- a letter committed here that never reached the remote
    ahead = snap.get('ahead')
    if ahead is not None:
        if ahead > 0:
            u = st.setdefault('unpushed', {'since': now, 'reported': []})
            elapsed = (now - u['since']) / 60
            todo = [t for t in ('U%d' % (i + 1) for i, m in enumerate(S.unpushed) if elapsed >= m)
                    if t not in u['reported']]
            if todo:
                u['reported'] += todo
                ev('UNPUSHED', 'alert_user', 'UNPUSHED', stage=todo[-1], commits=ahead, minutes=round(elapsed))
        else:
            st.pop('unpushed', None)

    # --- the protocol only ever adds: a rewritten history or a changed letter is something to look at
    h = snap.get('history')
    if h:
        ev('HISTORY', 'alert_user', 'HISTORY:%s' % (snap.get('sha') or '')[:8], what=h.get('what'),
           paths=[safe_path(x, 100) for x in (h.get('paths') or [])[:5]] or None,
           old=safe_path(h.get('old'), 12) if h.get('old') else None,
           new=safe_path(h.get('new'), 12) if h.get('new') else None, hint=HISTORY_HINT)

    if projects is None:
        return events

    first_pass = not st.get('adopted')           # the projects that exist when a peer is first seen are adopted quietly
    waiters_known = bool(snap.get('waiters_known', True))
    waiters = snap.get('waiters') or []

    for name in sorted(projects):
        p = projects[name]
        r = regp.get(name)
        is_new = r is None
        if r is None:
            r = regp[name] = {'status': 'active', 'duties': [], 'note': '', 'first_seen': now}
            if first_pass:
                r['adopted'] = True
        if r.get('status') == 'archived':
            outages.pop(name, None)
            continue
        announce_new = is_new and not first_pass
        live = [w for w in waiters if covers(w, name)] if waiters_known else []
        n_unread = len(p['unread'])
        duties = r.get('duties') or []

        if live:
            ow = next((w for w in live if w.get('owner')), None)
            if ow:
                r['last_owner'] = owner_record(ow['owner'], now, host)
                owner_info, owner_status = ow['owner'], ow['owner'].get('status')
            else:
                owner_info, owner_status = None, None
            r['last_waiter_seen'] = now
            owner_alive = True
        else:
            o = (snap.get('owners') or {}).get(name)
            owner_alive = o.get('alive') if o else False
            if owner_alive is None:
                owner_alive = True            # cannot verify from this machine: do not cry wolf
            owner_info, owner_status = (o.get('info'), o.get('status')) if o else (None, None)
        owner_ev = owner_summary(owner_info, owner_status) if owner_info else (
            {'name': (r.get('last_owner') or {}).get('name'), 'status': 'unknown'} if r.get('last_owner') else None)
        expected = bool(r.get('last_waiter_seen') or duties or r.get('watch'))
        can_nudge = owner_alive and owner_ev is not None      # a session we know of that could be messaged
        alerted = False      # the whole project was already reported in this pass: fold the per-letter events into it

        # --- a project nobody reads
        if announce_new and not live and waiters_known:
            alerted = True
            ts = [t for t in (letter_epoch(i, tz) for i in p['unread']) if t is not None]
            ev('NEW_PROJECT', 'ask_user', 'NEW_PROJECT:' + safe(name), project=safe(name), unread=n_unread,
               earliest_unread_age_min=round((now - min(ts)) / 60) if ts else None,
               unread_ids=[safe(i) for i in p['unread'][-5:]] or None)

        # --- nobody is waiting although somebody should be
        seen_gone = 0.0                      # the round that first saw that nobody waits any more (0: nobody ever did)
        if live:
            outages.pop(name, None)
        elif expected and waiters_known:
            kind = 'W' if owner_alive else 'O'
            o = outages.get(name)
            if o is None:
                o = outages[name] = {'since': max(r.get('last_waiter_seen') or 0, observe_start, 0), 'seen': now,
                                     'kind': kind, 'reported': []}
            elif o['kind'] != kind:
                o['kind'] = kind
                o['reported'] = []
            seen_gone = o.get('seen', o['since'])                  # (a state file of 0.1.3 has only the other one)
            ladder = S.waiter if kind == 'W' else S.owner
            elapsed = (now - o['since']) / 60
            todo = [t for t in ('%s%d' % (kind, i + 1) for i, m in enumerate(ladder) if elapsed >= m)
                    if t not in o['reported']]
            if todo:
                o['reported'] += todo
                top = todo[-1]
                if kind == 'W':
                    ev('WAITER_DOWN', 'nudge_owner' if top == 'W1' else 'alert_user', 'OUTAGE:' + safe(name),
                       project=safe(name), stage=top, down_min=round(elapsed), unread=n_unread, owner=owner_ev,
                       duties=duties or None)
                else:
                    alerted = True
                    ev('OWNER_DOWN', 'alert_user' if (duties or n_unread) else 'ask_user', 'OUTAGE:' + safe(name),
                       project=safe(name), stage=top, down_min=round(elapsed), unread=n_unread, last_owner=owner_ev,
                       duties=duties or None)

        # --- unread letters
        # the O ladder keeps reminding about an ownerless project, but only one that is expected to be watched
        outage_covers = expected and waiters_known and not live and not owner_alive
        # A letter ends the `pigeon wait` that was waiting for it, and whoever that woke gets some minutes to read it. They
        # count from the round that first sees that nobody waits any more, and not from the letter: when nobody has waited
        # for longer than that, a letter is an event in the round that sees it.
        grace = S.new_grace_min if owner_alive else S.owner[0]       # ownerless: the same debounce as the O1 alert
        nobody_has_it = waiters_known and not live and owner_status != 'busy' and (now - seen_gone) / 60 >= grace
        for lid in p['unread']:
            key = '%s/%s' % (name, lid)
            ls = letters.get(key)
            if ls is None:
                ls = letters[key] = {'first_seen': now, 'reported': []}
            t0 = letter_epoch(lid, tz) or ls['first_seen']
            age_min = max(0.0, (now - t0) / 60)
            sat = []
            if nobody_has_it or alerted:               # (an alert about the whole project has counted this letter)
                sat.append('NEW')
            for i, m in enumerate(S.stale):
                if age_min >= m:
                    sat.append('S%d' % (i + 1))
            todo = [t for t in sat if t not in ls['reported']]
            if not todo:
                continue
            ls['reported'] += todo
            if alerted:
                continue                 # the whole story about this project was told in this pass
            if outage_covers:
                if 'NEW' not in todo:
                    continue
                top = 'NEW'
            else:
                top = todo[-1]
            if top == 'NEW':
                action = 'forward_to_owner' if can_nudge else 'ask_user'
            elif top == 'S1':
                if live and owner_status == 'busy':
                    continue             # a healthy waiter and a busy owner: it will get to it
                action = 'nudge_owner' if can_nudge else 'ask_user'
            else:
                action = 'alert_user'
            ev('NEW' if top == 'NEW' else 'STALE', action, 'LETTER:%s/%s' % (safe(name), safe(lid)), project=safe(name), letter=safe(lid),
               stage=top, age_min=round(age_min), waiter=bool(live), owner=owner_ev, duties=duties or None)

    st['adopted'] = True
    # forget letters that were marked seen (and outages of projects that vanished)
    unread_keys = {'%s/%s' % (n, i) for n, p in projects.items() for i in p['unread']}
    for k in list(letters):
        if k not in unread_keys:
            del letters[k]
    for n in list(outages):
        if n not in projects:
            del outages[n]
    return events


def moot(e: Dict[str, Any], snap: Dict[str, Any], reg: Dict[str, Any]) -> bool:
    """True when the condition behind an event no longer holds, so nobody has to act on it any more (the sentinel then
    acknowledges the event itself). Only judges what this cycle could actually see."""
    kind = e.get('event')
    proj = e.get('project')
    projects = snap.get('projects')
    if kind in ('NEW', 'STALE'):
        if projects is None:
            return False
        p = projects.get(proj)
        return p is None or e.get('letter') not in {safe(i) for i in p['unread']}
    if kind in ('WAITER_DOWN', 'OWNER_DOWN', 'NEW_PROJECT'):
        if projects is None or not snap.get('waiters_known', True):
            return False
        if proj not in projects:
            return True
        r = (reg.get('projects') or {}).get(proj) or {}
        if r.get('status') == 'archived':
            return True
        if any(covers(w, proj) for w in (snap.get('waiters') or [])):
            return True
        return kind == 'NEW_PROJECT' and bool(r.get('touched'))
    if kind == 'CHANGED':
        return snap.get('changed') == []
    if kind == 'FETCH_FAILING':
        # the same test `evaluate` uses to call the remote readable again: a fetch that works against an empty remote
        # still leaves origin/<branch> unreadable, and that must not acknowledge the event in the round that raised it
        return snap.get('fetch_ok') is True and snap.get('projects') is not None
    if kind == 'UNPUSHED':
        return snap.get('ahead') == 0
    return False


# ------------------------------------------------------------------------------------------- what people read

TEXT = {
    'zh-TW': {
        'NEW_PROJECT': '新專案 {project} 沒人負責，未讀 {unread} 封{age}',
        'OWNER_DOWN': '{project} 已 {down} 分鐘沒有人在看{who}，未讀 {unread} 封{duty}',
        'WAITER_DOWN': '{project} 已 {down} 分鐘沒有人掛 pigeon wait，未讀 {unread} 封{who}',
        'NEW': '{project} 有新信 {letter} 沒人在看{who}',
        'STALE': '{project} 的信 {letter} 已 {age_min} 分鐘沒標已讀',
        'CHANGED': '對方改了 {n} 個可能影響 session 的檔（{file0}{more}），請看過差異再 pigeon accept',
        'CHANGED_NOBASE': '信箱裡有可能影響 session 的檔，但這邊還沒有記錄過看過的基準版本，請先看過內容（pigeon review-diff）再 pigeon accept',
        'FETCH_FAILING': '連續 {fails} 次讀不到信箱 repo（git fetch 失敗，或 fetch 之後讀不到分支內容）',
        'UNPUSHED': '有 {commits} 個本機 commit 還沒推上去（約 {minutes} 分鐘），請執行 pigeon push，後面接上面方括號裡的信箱別名',
        'HISTORY': '信箱 repo 的歷史有異動：{what}{paths}。先別寄信，查清楚是誰、為什麼（SECURITY.md 第八節；git reflog show refs/remotes/origin/main）',
        'history_rewritten': '遠端被改寫過（force push）', 'history_modified': '已存在的信或附件被修改',
        'history_deleted': '已存在的信或附件被刪除',
        'age': '（最早約 {m} 分鐘前）', 'who_owner': '（負責 session「{name}」）',
        'who_gone': '（上一個負責 session「{name}」已不在）', 'duty': '；進行中職責：{d}', 'more': '…',
        'head': '[{peer}] 信箱有 {n} 件事沒人接：', 'head_re': '（提醒）[{peer}] 信箱有 {n} 件事沒人接：',
        'more_items': '• …另有 {n} 件',
        'foot': '詳情：`pigeon sentinel events`。信讀完標已讀（`pigeon new`、`pigeon seen`），其他事件處理掉或用 `pigeon sentinel ack` 確認後，就不會再通知。',
        'test': 'pigeon 哨兵的測試訊息：收到這則，表示通知設定是通的。',
        'started': 'pigeon 常駐哨兵已啟動：往後沒人接的信箱事件我會通知你，平常不會出聲。',
    },
    'en': {
        'NEW_PROJECT': 'new project {project} has no owner, {unread} unread{age}',
        'OWNER_DOWN': 'nobody has watched {project} for {down} min{who}, {unread} unread{duty}',
        'WAITER_DOWN': 'no `pigeon wait` on {project} for {down} min, {unread} unread{who}',
        'NEW': 'new letter {letter} in {project}, nobody is watching{who}',
        'STALE': 'letter {letter} in {project} has been unread for {age_min} min',
        'CHANGED': 'the other side changed {n} file(s) that can steer a session ({file0}{more}); review, then pigeon accept',
        'CHANGED_NOBASE': 'the mailbox has files that can steer a session, but no reviewed baseline is recorded yet; '
                          'review them (pigeon review-diff), then pigeon accept',
        'FETCH_FAILING': 'the mailbox repository could not be read {fails} times in a row (git fetch failed, or the '
                          'branch could not be read after it)',
        'UNPUSHED': '{commits} local commit(s) not pushed for about {minutes} min: run pigeon push followed by the '
                    'mailbox alias in the brackets above',
        'HISTORY': 'the history of the mailbox repository changed: {what}{paths}. Do not send until you know '
                   'who did it and why (SECURITY.md, section 8; git reflog show refs/remotes/origin/main)',
        'history_rewritten': 'the remote was rewritten (force push)',
        'history_modified': 'letters or attachments that already existed were changed',
        'history_deleted': 'letters or attachments that already existed were deleted',
        'age': ' (earliest about {m} min ago)', 'who_owner': ' (owner session "{name}")',
        'who_gone': ' (the previous owner session "{name}" is gone)', 'duty': '; open duty: {d}', 'more': '...',
        'head': '[{peer}] {n} mailbox item(s) nobody has picked up:',
        'head_re': '(reminder) [{peer}] {n} mailbox item(s) nobody has picked up:',
        'more_items': '- ...and {n} more',
        'foot': 'Details: `pigeon sentinel events`. Letters stop being reported once read and marked seen (`pigeon new`, `pigeon seen`); other events once resolved or acknowledged (`pigeon sentinel ack`).',
        'test': 'Test message from the pigeon sentinel: if you can read this, notifications work.',
        'started': 'The pigeon sentinel is running: I will tell you about mailbox events nobody picks up; otherwise quiet.',
    },
}


def text(lang: str, key: str, **kw: Any) -> str:
    t = TEXT.get(lang) or TEXT['en']
    return t[key].format(**kw) if kw else t[key]


def describe(e: Dict[str, Any], lang: str = 'zh-TW') -> str:
    """One line for a notification. Only fields the sentinel wrote itself, each cleaned of markup."""
    k = e.get('event')
    t = TEXT.get(lang) or TEXT['en']
    if k not in t:
        return clean_text(k, 40)
    own = e.get('owner') or e.get('last_owner')
    name = clean_text(own.get('name'), 40) if isinstance(own, dict) and own.get('name') else ''
    f: Dict[str, Any] = {
        'project': clean_text(e.get('project'), 40), 'letter': clean_text(e.get('letter'), 60),
        'unread': e.get('unread', '?'), 'down': e.get('down_min', '?'), 'age_min': e.get('age_min', '?'),
        'fails': e.get('fails', '?'), 'commits': e.get('commits', '?'), 'minutes': e.get('minutes', '?'),
        'age': t['age'].format(m=e['earliest_unread_age_min']) if e.get('earliest_unread_age_min') is not None else '',
        'who': '', 'duty': '', 'n': 0, 'file0': '', 'more': '', 'what': '', 'paths': '',
    }
    if name:
        f['who'] = (t['who_gone'] if k == 'OWNER_DOWN' else t['who_owner']).format(name=name)
    d = e.get('duties')
    if k == 'OWNER_DOWN' and isinstance(d, list) and d:
        f['duty'] = t['duty'].format(d=clean_text(d[0], 60))
    if k == 'HISTORY':
        f['what'] = t.get('history_' + str(e.get('what')), clean_text(e.get('what'), 30))
        ps = e.get('paths') if isinstance(e.get('paths'), list) else []
        f['paths'] = ' (%s%s)' % (clean_text(ps[0], 60), ', ...' if len(ps) > 1 else '') if ps else ''
    if k == 'CHANGED':
        if e.get('no_baseline'):
            return t['CHANGED_NOBASE']              # there is no file to name: nothing was ever reviewed here
        files = e.get('files') if isinstance(e.get('files'), list) else []
        f['n'] = len(files)
        f['file0'] = clean_text(files[0][8:] if str(files[0]).startswith('CHANGED ') else files[0], 50) if files else '?'
        f['more'] = t['more'] if len(files) > 1 else ''
    return t[k].format(**f)


MAX_LISTED = 5          # events one message names; the rest are counted ("...and N more") and named by the next one


def listed(due: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The events `compose_message` names for this `due` list. Only these may be recorded as told: an event that was
    merely counted has not reached anybody (and a coordinator reads `daemon_notified` as "do not tell the human again")."""
    return due[:MAX_LISTED]


def compose_message(peer: str, due: List[Dict[str, Any]], lang: str = 'zh-TW', reminder: bool = False) -> str:
    lines = [text(lang, 'head_re' if reminder else 'head', peer=clean_text(peer, 40), n=len(due))]
    bullet = '• ' if lang == 'zh-TW' else '- '
    shown = listed(due)
    for e in shown:
        lines.append(bullet + describe(e, lang))
    if len(due) > len(shown):
        lines.append(text(lang, 'more_items', n=len(due) - len(shown)))
    lines.append(text(lang, 'foot'))
    return '\n'.join(lines)
