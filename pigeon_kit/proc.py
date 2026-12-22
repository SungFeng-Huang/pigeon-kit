"""A portable view of the process table (Linux and macOS): `ps` only, no /proc parsing, standard library only.

The sentinel needs two things from it: whether a process named in a lock or registration file is still the same
process (pid + start time), and which agent session (if any) a process belongs to.
"""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, IO, List, NamedTuple, Optional, Set

from .util import clean_name, read_json


class Proc(NamedTuple):
    pid: int
    ppid: int
    uid: int
    stat: str
    start: str        # `lstart` as printed by ps: stable for the lifetime of a process, differs after pid reuse
    args: str


def parse_ps(text: str) -> Dict[int, Proc]:
    """Output of `ps -axo pid=,ppid=,uid=,stat=,lstart=,args=` (LC_ALL=C: lstart is five words)."""
    table: Dict[int, Proc] = {}
    for ln in text.splitlines():
        parts = ln.split(None, 9)
        if len(parts) < 9:
            continue
        try:
            pid, ppid, uid = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        start = ' '.join(parts[4:9])
        args = parts[9] if len(parts) > 9 else ''
        table[pid] = Proc(pid, ppid, uid, parts[3], start, args)
    return table


def snapshot(timeout: float = 20.0) -> Dict[int, Proc]:
    env = dict(os.environ, LC_ALL='C', LANG='C')
    try:
        r = subprocess.run(['ps', '-axo', 'pid=,ppid=,uid=,stat=,lstart=,args='], capture_output=True, text=True,
                           errors='replace', timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_ps(r.stdout) if r.returncode == 0 else {}


def pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True                  # exists, but belongs to somebody else
    return True


# ---------------------------------------------------------------------------------- running and ending children

def _kill_group(p: 'subprocess.Popen[Any]') -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)         # the child leads its own group (see run_group)
    except OSError:
        try:
            p.kill()
        except OSError:
            pass


# The process groups that a `run_group` call of this process is waiting for right now (the pid of the child is the id
# of its group). A sentinel that is asked to stop signals them all (`signal_groups`): that reaches what a child has
# started, and what is left of that when the child itself is gone, which the process table (parent links) cannot.
_GROUPS_LOCK = threading.Lock()
_GROUPS: Set[int] = set()


def signal_groups(sig: int = signal.SIGTERM) -> List[int]:
    """Send `sig` to every process group some `run_group` of this process is waiting for; returns the groups signalled."""
    hit: List[int] = []
    with _GROUPS_LOCK:
        for g in sorted(_GROUPS):
            try:
                os.killpg(g, sig)
                hit.append(g)
            except OSError:
                pass
    return hit


def as_text(data: bytes, exact: bool = False, errors: str = 'replace') -> str:
    """What a program printed, as text, with plain line ends (CRLF and CR become LF, as `universal_newlines` does it):
    right for words that a person reads. `exact` leaves every character what it is: in an address or a file name that git
    prints, a CR is part of it, and without it they would name something else."""
    text = data.decode('utf-8', errors)
    return text if exact else text.replace('\r\n', '\n').replace('\r', '\n')


def _captured(f: 'IO[bytes]', keep: Optional[int]) -> bytes:
    """What the child wrote into the file `f`: the first `keep` bytes (all of it when `keep` is None)."""
    f.seek(0)
    return f.read() if keep is None else f.read(max(int(keep), 0))


def run_group(argv: List[str], input_text: Optional[str] = None, timeout: Optional[float] = None,
              stdin_null: bool = False, env: Optional[Dict[str, str]] = None, keep: Optional[int] = None,
              reap_group: bool = True, as_bytes: bool = False) -> 'subprocess.CompletedProcess[Any]':
    """`subprocess.run(argv, capture_output=True, text=True, errors='replace', timeout=...)` for a child that needs no
    terminal, with differences that matter for a process that runs for weeks:
      * the child leads a process group (a session) of its own; when the time is up, or the caller is interrupted, the
        whole group is killed. `run` alone kills the direct child only: what that child started (the ssh under a git, a
        shell's jobs) would carry on, unsupervised. With `reap_group` (the default) what is left of the group when the
        child has ended by itself is killed too (an ssh that the git was killed under); `reap_group=False` leaves it
        alone (a command that deliberately started a background job);
      * the output goes to anonymous files, not to pipes: only the child is waited for. A grandchild that holds a pipe
        open (one that started a session of its own, which a kill of the group does not reach) cannot keep the caller
        waiting, and nothing has to be read while the child runs;
      * `keep` caps what is handed back of each of stdout and stderr, in bytes (default: all of it);
      * `as_bytes` hands back stdout and stderr as they are, for a caller that decodes them itself.
    Raises subprocess.TimeoutExpired like `run`; the other errors (a program that does not exist ...) are OSErrors, also
    like `run`."""
    files: List[IO[bytes]] = []
    try:
        out_f, err_f = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        files += [out_f, err_f]
        stdin: Any = subprocess.DEVNULL if stdin_null else None
        if input_text is not None:
            in_f = tempfile.TemporaryFile()
            files.append(in_f)
            in_f.write(input_text.encode('utf-8', 'replace'))
            in_f.flush()
            in_f.seek(0)
            stdin = in_f
        p = subprocess.Popen(argv, stdin=stdin, stdout=out_f, stderr=err_f, start_new_session=True, env=env)
        with _GROUPS_LOCK:
            _GROUPS.add(p.pid)
        try:
            try:
                p.wait(timeout=timeout)
            except BaseException:                 # the time is up, or a signal handler raised: nothing may be left over
                _kill_group(p)
                try:
                    p.wait(timeout=5)             # reap it (a child that cannot be killed is left to the interpreter)
                except Exception:                 # noqa: BLE001
                    pass
                raise
            if reap_group:
                _kill_group(p)
        finally:
            with _GROUPS_LOCK:
                _GROUPS.discard(p.pid)
        said, complained = _captured(out_f, keep), _captured(err_f, keep)
        if as_bytes:
            return subprocess.CompletedProcess(argv, p.returncode, said, complained)
        return subprocess.CompletedProcess(argv, p.returncode, as_text(said), as_text(complained))
    finally:
        for f in files:
            try:
                f.close()
            except OSError:
                pass


def descendants(table: Dict[int, Proc], pid: int) -> List[int]:
    """Everything `pid` has started, and what that started in turn (by the parent links of the process table)."""
    kids: Dict[int, List[int]] = {}
    for p in table.values():
        kids.setdefault(p.ppid, []).append(p.pid)
    found: List[int] = []
    todo = [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in found and c != pid:
                found.append(c)
                todo.append(c)
    return found


def terminate_descendants(pid: int, table: Optional[Dict[int, Proc]] = None, sig: int = signal.SIGTERM,
                          ps_timeout: float = 20.0) -> List[int]:
    """`sig` (SIGTERM) to everything `pid` has started (the sentinel's git fetches and what they run): used when it is
    asked to stop, so that it does not have to wait for a fetch that hangs. Returns the pids that were signalled. What a
    process started and lost (a child whose parent has ended is adopted by init) is not found this way: see
    `signal_groups` for what `run_group` started."""
    table = table if table is not None else snapshot(timeout=ps_timeout)
    hit = []
    for c in descendants(table, pid):
        try:
            os.kill(c, sig)
            hit.append(c)
        except OSError:
            pass
    return hit


def is_alive(table: Dict[int, Proc], pid: Any, start: Optional[str] = None) -> bool:
    """Is `pid` the same process as when `start` was recorded? Without a process table (no `ps`) only the weaker
    "does the pid exist" can be answered."""
    try:
        if not table:
            return pid_exists(int(pid))
        p = table.get(int(pid))
    except (TypeError, ValueError):
        return False
    if p is None or p.stat.startswith(('Z', 'X')):
        return False
    return start is None or start == p.start


def self_start(table: Optional[Dict[int, Proc]] = None) -> Optional[str]:
    table = table if table is not None else snapshot()
    p = table.get(os.getpid())
    return p.start if p else None


def linux_starttime(pid: int) -> Optional[str]:
    """Field 22 of /proc/<pid>/stat (what Claude Code records as `procStart`); None where /proc is not available."""
    try:
        s = Path('/proc/%d/stat' % pid).read_text(errors='replace')
    except OSError:
        return None
    i = s.rfind(')')
    rest = s[i + 1:].split() if i >= 0 else []
    return rest[19] if len(rest) >= 20 else None


# ------------------------------------------------------------------------------- agent sessions (optional)

def session_info(sessions_dir: Optional[Path], table: Dict[int, Proc], pid: int) -> Optional[dict]:
    """An agent session is a pid that has <sessions_dir>/<pid>.json (the Claude Code layout) and is still the same
    process. Optional: without a sessions directory the sentinel simply has no owner information."""
    if sessions_dir is None:
        return None
    j = read_json(Path(sessions_dir) / ('%d.json' % pid), None)
    if not isinstance(j, dict):
        return None
    p = table.get(pid)
    if p is None or p.stat.startswith(('Z', 'X')):
        return None
    ps = str(j.get('procStart') or '')
    lin = linux_starttime(pid)
    if ps and lin is not None and ps != lin:
        return None                     # the pid was reused by another process
    return {'pid': pid, 'procStart': ps or None, 'sessionId': j.get('sessionId'),
            'hostSessionId': j.get('hostSessionId'), 'name': clean_name(j.get('name')), 'cwd': j.get('cwd'),
            'status': j.get('status'), 'start': p.start}


def owner_of(sessions_dir: Optional[Path], table: Dict[int, Proc], pid: int) -> Optional[dict]:
    """The nearest ancestor of `pid` that is an agent session."""
    if sessions_dir is None:
        return None
    seen = {pid}
    cur = pid
    for _ in range(40):
        p = table.get(cur)
        if p is None:
            return None
        parent = p.ppid
        if parent <= 1 or parent in seen:
            return None
        seen.add(parent)
        info = session_info(sessions_dir, table, parent)
        if info:
            return info
        cur = parent
    return None
