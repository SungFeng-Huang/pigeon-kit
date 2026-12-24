"""Everything that talks to git. A mailbox clone is only ever touched through these helpers.

Rules that hold for every call:
  * git never waits for a password on a terminal (GIT_TERMINAL_PROMPT=0); for background callers ssh is put in
    BatchMode too, so a missing key fails fast instead of hanging a waiter forever;
  * only one writer at a time per clone: `lock()` uses the directory <git-dir>/mail.lock (the same lock the
    original shell tool used, so old and new tools can share a clone). Every git command that runs under it touches
    the directory first, so a lock counts as left behind only when nothing has happened under it for LOCK_STALE_S;
    two processes that find the same stale lock do not both remove it (the removal is a critical section of its own);
  * nothing is ever force-pushed, and letters are only ever added;
  * a pull that loses a race with another fetch of the same clone is tried again (`Repo.pull`), and the fetch that the
    sentinel and the waiters run leaves .git/FETCH_HEAD alone where git can (`Repo.fetch`);
  * what comes out of the repository is read with a limit (`Repo.show`, `Repo.diff_text`) and with a time limit that
    also ends what git started, so that a file or a remote that somebody made hostile cannot take the memory or the
    time of the machine that merely looks at it;
  * whatever git says is shown with the credentials of any address in it masked.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

from . import proc
from .util import (PigeonError, SHORT_NAME_RE, SSH_SCHEMES, for_shell, on_github, redact_text, server_name,
                   take_apart)

# A lock older than this, with nothing touched under it since, was left by a process that died. Every git command under
# the lock renews it, and whatever comes between two of them is stopped long before this age: a pull or a push after 300 s,
# the two programs that read a PDF (guard.PDF_READERS) after 360 s together. So a live lock never gets near it.
LOCK_STALE_S = 900
LOCK_WAIT_S = 600                # how long a command waits for the lock before it gives up (less than LOCK_STALE_S: a
                                # lock is cleared by the next command that finds it stale, not by one that already gave up)
LOCK_BREAK_STALE_S = 60         # the folder that makes removing a stale lock a critical section: a breaker died halfway
READ_LIMIT = 8_000_000          # the most a file of the mailbox that we read into memory may have (mailbox.json ...)
DIFF_LIMIT = 1_000_000          # the most of a diff that is shown to a person (the rest is cut, and the cut is said)
TREE_LIMIT = 32_000_000         # the most that the list of file names of a tree may have (it is read into memory: the
                                # other side can push any number of tiny files)
MAX_UNPUSHED = 200              # more commits than this waiting to be pushed are not looked at one by one: a person looks

# `git pull` reads .git/FETCH_HEAD right after its own fetch. A second fetch in the same clone (the sentinel's, a
# waiter's, one typed by hand) rewrites that file in between, or two fetches move origin/<branch> in the same instant:
# git then stops with one of these messages before it has rebased anything, and the same pull a moment later works.
# (tests/test_core.py, GitRaceTests, holds one fetch up inside a slow upload-pack to show it.)
PULL_RACE_SIGNS = ('cannot rebase onto multiple branches', 'no candidate for rebasing', 'cannot lock ref')
PULL_TRIES = 3
PULL_RETRY_S = 1.0              # pause before the second try; the third try waits twice as long

# `git fetch --no-write-fetch-head` exists since git 2.29. A git that does not know it answers 129 (usage error):
# it is asked without the option from then on.
_NO_WRITE_FETCH_HEAD = [True]

# What goes into the repository must be the bytes that were checked: neither a git setting (core.autocrlf) nor, as far as
# a setting can tell, a conversion rule may change them on their way in. (A .gitattributes rule of the repository still
# can, and `send_letter` notices that: it compares what git stored with what was checked.)
NO_CONVERSION = {'core.autocrlf': 'false', 'core.safecrlf': 'false'}


class PushBlocked(PigeonError):
    """A push that was stopped by pigeon's own check, after a pull and before git was asked to push: retrying does not
    help (the commits are what they are), so it is not retried and not reported as "could not be pushed"."""

    def __init__(self, why: str):
        super().__init__('blocked: ' + why)


def parse_host(url: str) -> Optional[str]:
    """github.com for git@github.com:o/r.git, ssh://git@github.com/o/r.git and https://github.com/o/r.git;
    None for local paths and file:// URLs."""
    return server_name(take_apart((url or '').strip()).host) or None


@functools.lru_cache(maxsize=None)
def ssh_settings(dest: str, port: str = '') -> Dict[str, str]:
    """What ssh uses for `dest` ([user@]host), and a port if the address has one, as git hands them over:
    {'hostname': ..., 'user': ..., 'port': ...}. `ssh -G` prints the settings for a destination, ~/.ssh/config read, and
    connects to nothing. Empty when ssh cannot say. (It is asked about every name that PLAIN_SERVER_RE of util.py takes for
    one of a server, and never about something that it would take for an option.)"""
    if not re.match(r'^(?:[A-Za-z0-9_][A-Za-z0-9._-]*@)?[A-Za-z0-9_:][A-Za-z0-9._:-]*\Z', dest):
        return {}
    try:
        r = subprocess.run(['ssh', '-G'] + (['-p', port] if port else []) + [dest], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    said = dict(re.findall(r'^(hostname|user|port) (\S+)', proc.as_text(r.stdout), re.MULTILINE))
    return said if r.returncode == 0 and len(said) == 3 else {}


def rewritten(url: str, clone: Path) -> str:
    """What the `url.<base>.insteadOf` rules of this machine make of the address of a clone that could not be made: git only
    reads its settings for that. A rule can count for some folders or some remotes only (`includeIf "gitdir:..."`,
    `includeIf "hasconfig:remote.*.url:..."`), so git is told that it is in that clone (the folder is still there), and asked
    in general where that does not work. Empty when it cannot say."""
    ask = ['git', '-C', '/', '-c', 'remote.origin.url=' + url, 'ls-remote', '--get-url', '--', url]
    for there in ({'GIT_DIR': os.path.abspath(str(clone / '.git'))}, {}):
        try:
            r = subprocess.run(ask, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, env=dict(os.environ, **there))
        except (OSError, subprocess.TimeoutExpired):
            return ''
        if r.returncode == 0:
            return proc.as_text(r.stdout).strip()
    return ''


class Address(NamedTuple):
    """Where an address of git leads to, as `by_its_server` works it out."""
    server: Optional[str]                    # lower case; None for a path of this machine
    url: str                                 # in full, with what ssh puts in
    certain: bool                            # False: `server` is a name that could stand for any server


def by_its_server(url: str) -> Address:
    """~/.ssh/config can give a server names of its own, and somebody with two GitHub accounts usually has some
    (`Host github-work` with `HostName github.com`, for addresses like git@github-work:owner/repo.git): ssh is asked. A name
    that it cannot explain, or that has no dot in the end, could stand for any server."""
    at = take_apart(url)
    host = server_name(at.host)
    if not host or on_github(host) or at.scheme not in SSH_SCHEMES:
        return Address(host or None, url, not SHORT_NAME_RE.match(host))
    said = ssh_settings('%s@%s' % (at.user, at.host) if at.user else at.host, at.port)
    if not said:
        return Address(host, url, False)
    server = said['hostname'].lower()
    # git decodes %XX in this form of an address, and `host:path` and `host:~/path` are both below the home there
    path = ('' if at.path.startswith('/') else '/' if at.path.startswith('~') else '/~/') + at.path.replace('%', '%25')
    return Address(server_name(server),
                   'ssh://%s@%s:%s%s' % (said['user'], '[%s]' % server if ':' in server else server, said['port'], path),
                   not SHORT_NAME_RE.match(server_name(server)))


class Commit(NamedTuple):
    """One commit that waits to be pushed, as `Repo.unpushed_commits` reports it."""
    sha: str
    parents: List[str]
    author: str                              # the e-mail address of the author line
    committer: str                           # ... and of the committer line
    message: str
    changes: List[Tuple[str, str, str]]      # against its parent: (status A/M/D/T, path, mode of the new file)


def _email_of(line: str) -> str:
    m = re.search(r'<([^<>]*)>', line)
    return m.group(1) if m else ''


def _kill_group(child: 'subprocess.Popen[bytes]') -> None:
    """The child leads a group of its own (start_new_session): the whole group goes, what it started included."""
    if child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except OSError:
        try:
            child.kill()
        except OSError:
            pass


class Repo:
    def __init__(self, path: Path, branch: str = 'main', background: bool = False):
        self.path = Path(path)
        self.branch = branch
        self.background = background
        self._lock_dir: Optional[Path] = None           # set while this object holds the lock of the clone
        self.last_push_problem = ''                     # what git said when the last push_with_retry gave up
        self.last_fetch_problem = ''                    # what git said when the last fetch failed ('' after one that worked)
        self.last_take_back_problem = ''                # what git said when the last `take_back` could not finish
        self.last_take_back_undone = False              # ... and whether the branch did go back (its files may still be staged)

    def _renew_lock(self) -> None:
        """A command that runs under the lock keeps it young (see LOCK_STALE_S)."""
        if self._lock_dir is not None:
            try:
                os.utime(str(self._lock_dir))
            except OSError:
                pass

    @property
    def ref(self) -> str:
        """The remote-tracking branch by its FULL name. A short `origin/main` names a tag of that name first, when the
        clone has one (git prefers a tag to a remote-tracking branch, and `git fetch` brings along a tag that points into
        what it downloads): whoever can push to the mailbox could then make every later look at "origin/main" read an old
        commit, and hide a letter or a change of a steering file. Nothing pigeon reads, pulls or pushes is named by a
        short name."""
        return 'refs/remotes/origin/%s' % self.branch

    @property
    def head_ref(self) -> str:
        """The branch of this clone, and of the remote, by its full name (a tag called `main` would win against `main`)."""
        return 'refs/heads/%s' % self.branch

    def _env(self) -> dict:
        env = dict(os.environ)
        env['GIT_TERMINAL_PROMPT'] = '0'
        if self.background and not env.get('GIT_SSH_COMMAND') and not env.get('GIT_SSH'):
            try:
                r = subprocess.run(['git', '-C', str(self.path), 'config', '--get', 'core.sshCommand'],
                                   capture_output=True, text=True, timeout=30)
                configured = bool(r.stdout.strip())
            except (subprocess.TimeoutExpired, OSError):      # cannot find out: the safe default is the one below
                configured = False
            if not configured:
                env['GIT_SSH_COMMAND'] = 'ssh -o BatchMode=yes -o ConnectTimeout=20'
        return env

    def run(self, *args: str, check: bool = True, timeout: float = 120, input_text: Optional[str] = None,
            env_extra: Optional[dict] = None, conf: Optional[Dict[str, str]] = None,
            names: bool = False) -> subprocess.CompletedProcess:
        """`conf`: git settings for this one command (`-c key=value`). What git prints on standard output is data (an
        address, a file name, an object), so every character of it stays what it is, a CR too; its words on standard error
        get plain line ends. `names`: the output is file names that go back to git, so bytes that are not UTF-8 stay what
        they are as well (as Python keeps them in a file name)."""
        cmd = ['git', '-C', str(self.path), '-c', 'core.quotepath=false']
        for key, value in (conf or {}).items():
            cmd += ['-c', '%s=%s' % (key, value)]
        cmd += list(args)
        env = self._env()
        if env_extra:
            env.update(env_extra)
        self._renew_lock()
        try:
            if self.background:
                # nobody types into a background caller (the sentinel, a waiter; ssh is in BatchMode): its git leads a
                # group of its own, so that when the time is up the ssh under it ends too. `subprocess.run` ends only the
                # git, and a hung ssh would carry on, unsupervised. (A foreground git keeps the terminal: ssh may ask
                # there whether to trust a host.)
                done = proc.run_group(cmd, input_text=input_text, timeout=timeout, env=env, as_bytes=True)
            else:
                done = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env,
                                      input=None if input_text is None else input_text.encode('utf-8', 'replace'))
        except subprocess.TimeoutExpired:
            raise PigeonError('git %s timed out after %d s' % (args[0] if args else '?', int(timeout)))
        except FileNotFoundError:
            raise PigeonError('git is not installed (or not on PATH)')
        r = subprocess.CompletedProcess(
            cmd, done.returncode, proc.as_text(done.stdout, exact=True, errors='surrogateescape' if names else 'replace'),
            proc.as_text(done.stderr))
        if check and r.returncode != 0:
            # masked first, cut after: a token near the end of a long line must not survive in the part that is kept
            raise PigeonError('git %s failed: %s' % (args[0] if args else '?', self.said(r)[:400]))
        return r

    def _stream(self, args: List[str], on_chunk: Callable[[bytes], object], limit: Optional[int] = None,
                timeout: float = 300.0, fail: str = '') -> bool:
        """Run `git <args>` and hand what it prints on standard output, in pieces, to `on_chunk`: constant memory,
        whatever the size. With a `limit`, no more than that many bytes are handed over: when there is more, git is
        ended and the answer is True ("cut"). After `timeout` seconds git is ended with everything it started. A
        failure raises PigeonError (`fail`, or "git <command> failed", followed by what git said, credentials masked)."""
        cmd = ['git', '-C', str(self.path), '-c', 'core.quotepath=false'] + list(args)
        self._renew_lock()
        err = tempfile.TemporaryFile()                  # a file, not a pipe: nothing can fill up and block git
        try:
            child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, env=self._env(), start_new_session=True)
        except FileNotFoundError:
            err.close()
            raise PigeonError('git is not installed (or not on PATH)')
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            _kill_group(child)

        timer = threading.Timer(timeout, stop)
        timer.daemon = True
        timer.start()
        cut = False
        completed = False
        got = 0
        said = ''
        rc = None
        try:
            assert child.stdout is not None
            while True:
                want = (1 << 20) if limit is None else min(1 << 20, limit + 1 - got)
                chunk = child.stdout.read(want)
                if not chunk:
                    break
                got += len(chunk)
                if limit is not None and got > limit:
                    cut = True
                    on_chunk(chunk[:len(chunk) - (got - limit)])
                    break
                on_chunk(chunk)
            completed = True
        finally:
            timer.cancel()
            try:
                if child.stdout is not None:
                    child.stdout.close()
            except OSError:
                pass
            if not completed or cut:
                _kill_group(child)
            try:
                rc = child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                _kill_group(child)
                rc = child.wait()
            try:
                err.seek(0)
                raw = err.read(4001)                    # one byte more than is kept: is there more?
                said = raw[:4000].decode('utf-8', 'replace')
                if len(raw) > 4000:
                    # a cut in the middle of a word can leave half of an address, and half of an address is not
                    # recognised as one (its credentials would not be masked): whole words only
                    said = said.rsplit(None, 1)[0] if said.split(None, 1)[1:] else ''
                said = said.strip()
            finally:
                err.close()
        if timed_out.is_set():
            raise PigeonError('git %s timed out after %d s' % (args[0] if args else '?', int(timeout)))
        if cut:
            return True
        if rc != 0:
            raise PigeonError('%s: %s' % (fail or 'git %s failed' % (args[0] if args else '?'),
                                          redact_text(said, self.addresses())[:300]))
        return False

    # ----------------------------------------------------------------------------------- reading

    def is_repo(self) -> bool:
        if not self.path.is_dir():
            return False
        r = self.run('rev-parse', '--git-dir', check=False)
        return r.returncode == 0

    def fetch(self, timeout: float = 120) -> bool:
        """`git fetch -q --prune origin`, without touching .git/FETCH_HEAD where git can leave it alone (2.29 and later).
        Nothing here reads that file, but a `git pull` of the same clone does, right after its own fetch, and a fetch
        that rewrote it in between makes that pull fail (see PULL_RACE_SIGNS). `--prune`: a branch that was deleted on
        the remote does not stay behind as a stale origin/<branch> that every later look takes for the truth. What git
        said when it failed stays in `last_fetch_problem`."""
        self.last_fetch_problem = ''
        try:
            flags = ['--no-write-fetch-head'] if _NO_WRITE_FETCH_HEAD[0] else []
            r = self.run('fetch', '-q', '--prune', *flags, 'origin', check=False, timeout=timeout)
            if flags and r.returncode == 129:              # git's usage error: this git does not know the option
                _NO_WRITE_FETCH_HEAD[0] = False
                r = self.run('fetch', '-q', '--prune', 'origin', check=False, timeout=timeout)
            if r.returncode != 0:
                self.last_fetch_problem = self.said(r)[:400] or 'git fetch failed'
            return r.returncode == 0
        except PigeonError as ex:
            self.last_fetch_problem = str(ex)
            return False

    def ls_tree(self, ref: Optional[str] = None) -> List[str]:
        """Every path of the tree at `ref`, as git has it: NUL-separated, so that a name with a quote, a newline or a
        backslash is the name it is (git would otherwise print it quoted, as a different string that no rule matches)."""
        where = ref or self.ref
        parts: List[bytes] = []
        if self._stream(['ls-tree', '-r', '-z', '--name-only', where], parts.append, limit=TREE_LIMIT,
                        fail='cannot read %s in %s' % (where, self.path)):
            raise PigeonError('%s in %s lists more than %d bytes of file names, far more than a mailbox has (somebody '
                              'put a very large number of files into it). Look at it yourself: `git -C %s ls-tree -r '
                              '--name-only %s | head`' % (where, self.path, TREE_LIMIT, for_shell(self.path), where))
        return [p for p in b''.join(parts).decode('utf-8', 'replace').split('\0') if p]

    def show(self, path: str, ref: Optional[str] = None, max_bytes: int = READ_LIMIT) -> bytes:
        """The content of a file as it is in `ref` (default origin/<branch>), read into memory: so only up to a
        limit. The other side can put any file into the repository, and a very large one must not be able to take
        the memory of the machine that merely looks at it. One git process reads it and is stopped at the limit: there
        is no separate size check that a moving ref could make out of date."""
        where = ref or self.ref
        spec = '%s:%s' % (where, path)
        parts: List[bytes] = []
        if self._stream(['cat-file', 'blob', spec], parts.append, limit=max_bytes, fail='cannot read %s in %s' % (path, where)):
            size = self.run('cat-file', '-s', spec, check=False).stdout.strip()      # only to say how large (a message)
            how_large = 'is %s bytes' % size if size.isdigit() else 'is larger than that'
            raise PigeonError('%s in %s %s, more than the %d that this tool reads into memory (somebody put a very large '
                              'file where a small one belongs)' % (path, where, how_large, max_bytes))
        return b''.join(parts)

    def blob_sha256(self, path: str, ref: Optional[str] = None, timeout: float = 300) -> str:
        """sha256 of a file as it is in `ref`, streamed through the hash: any size, constant memory."""
        where = ref or self.ref
        h = hashlib.sha256()
        self._stream(['cat-file', 'blob', '%s:%s' % (where, path)], h.update, timeout=timeout,
                     fail='cannot read %s in %s' % (path, where))
        return h.hexdigest()

    def export_blob(self, path: str, ref: str, dest: Path, limit: int, timeout: float = 300) -> bool:
        """Write a file as it is in `ref` to `dest` (a new file), at most `limit` bytes. True: it is larger than that."""
        with open(str(dest), 'xb') as f:
            return self._stream(['cat-file', 'blob', '%s:%s' % (ref, path)], f.write, limit=limit, timeout=timeout,
                                fail='cannot read %s in %s' % (path, ref))

    def diff_text(self, base: str, head: str, paths: List[str], limit: int = DIFF_LIMIT) -> Tuple[str, bool]:
        """`git diff <base> <head> -- <paths>` as text, at most `limit` bytes; (text, whether it was cut). No external
        diff program and no text conversion filter is run."""
        parts: List[bytes] = []
        cut = self._stream(['diff', '--no-ext-diff', '--no-textconv', base, head, '--'] + list(paths), parts.append,
                           limit=limit, fail='cannot diff %s..%s' % (base[:12], head[:12]))
        return b''.join(parts).decode('utf-8', 'replace'), cut

    def exists_in(self, path: str, ref: Optional[str] = None) -> bool:
        return self.run('cat-file', '-e', '%s:%s' % (ref or self.ref, path), check=False).returncode == 0

    def rev(self, ref: str) -> Optional[str]:
        r = self.run('rev-parse', '--verify', '-q', ref, check=False)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None

    def remote_url(self, raw: bool = False) -> str:
        """The fetch address as git has it: only the line end that git adds is taken off (a space, or a CR, at the end of an
        address is part of it). `raw`: for comparing; bytes that are not UTF-8 stay what they are (not for printing)."""
        r = self.run('remote', 'get-url', 'origin', check=False, names=raw)
        if r.returncode != 0:
            return ''
        return r.stdout[:-1] if r.stdout.endswith('\n') else r.stdout

    def given_url(self) -> str:
        """The address of `origin` as somebody gave it (`remote.origin.url`). `remote_url` is what the
        `url.<base>.insteadOf` rules of this machine make of it, and what git uses."""
        r = self.run('config', '-z', '--get-all', 'remote.origin.url', check=False)
        return r.stdout.split('\0', 1)[0] if r.returncode == 0 else ''

    def push_urls(self, raw: bool = False) -> List[str]:
        """The addresses a push of `origin` goes to: `remote.origin.pushurl` (every one), `pushInsteadOf` rules applied;
        the fetch address when there is no push address of its own. Empty when git cannot tell. `raw`: see remote_url."""
        r = self.run('remote', 'get-url', '--push', '--all', 'origin', check=False, names=raw)
        return [ln for ln in r.stdout.split('\n') if ln.strip()] if r.returncode == 0 else []

    def addresses(self) -> List[str]:
        """Every address of `origin`: what git uses to fetch, what was given, and where a push goes. None when git cannot
        tell (this is asked when something else has failed, and that is what somebody has to hear about)."""
        try:
            return [self.remote_url(), self.given_url()] + self.push_urls()
        except PigeonError:
            return []

    def said(self, r: subprocess.CompletedProcess) -> str:
        """What git said when something failed, as it may be shown: a secret in an address of this clone can come back in it."""
        return redact_text((r.stderr or r.stdout or '').strip(), self.addresses())

    def remote_hosts(self) -> List[str]:
        """The servers (lower case) that this clone fetches from and pushes to, whatever this machine calls them: the rules
        of git (`url.<base>.insteadOf`) are applied and ~/.ssh/config is read. A local path has none. Where the name could
        stand for any server, the one of the address as it was given counts too."""
        out: List[str] = []
        for url in [self.remote_url()] + self.push_urls():
            at = by_its_server(url)
            for name in (at.server, None if at.certain else by_its_server(self.given_url()).server):
                if name and name not in out:
                    out.append(name)
        return out

    def config_get(self, key: str) -> str:
        return self.run('config', '--get', key, check=False).stdout.strip()

    def current_branch(self) -> str:
        """The branch HEAD is on ('' when it is detached). `--short` is not used: it prints `heads/main` when a tag
        called `main` exists as well."""
        full = self.run('symbolic-ref', '-q', 'HEAD', check=False).stdout.strip()
        return full[len('refs/heads/'):] if full.startswith('refs/heads/') else ''

    def ahead_of_origin(self) -> Optional[int]:
        """How many commits HEAD is ahead of origin/<branch>; None when that cannot be told (no such remote branch is
        known: it was never fetched or never pushed). "Cannot tell" is not the same as "nothing to push"."""
        r = self.run('rev-list', '--count', '%s..HEAD' % self.ref, check=False)
        try:
            return int(r.stdout.strip())
        except ValueError:
            return None

    def identity(self, conf: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """The e-mail addresses git will put on the next commit, author and committer, as `git var` reports them (`conf`:
        as they would be with these settings). That counts the GIT_AUTHOR_* and GIT_COMMITTER_* environment variables,
        which win over user.email."""
        out = {}
        for role, var in (('author', 'GIT_AUTHOR_IDENT'), ('committer', 'GIT_COMMITTER_IDENT')):
            r = self.run('var', var, check=False, conf=conf)
            m = re.search(r'<([^<>]*)>', r.stdout) if r.returncode == 0 else None
            out[role] = m.group(1) if m else ''
        return out

    def unpushed_commits(self, limit: int = MAX_UNPUSHED) -> List[Commit]:
        """The commits that wait to be pushed (origin/<branch>..HEAD), oldest first, each one looked at on its own. A
        net change from origin/<branch> to HEAD would hide a commit that adds something and a later one that takes it
        out again, though everything in both of them goes out with the push."""
        if self.rev(self.ref) is None:
            raise PigeonError('there is no %s in this clone yet: nothing was fetched from, or pushed to, the branch '
                              '(the first push of a new mailbox is done by hand: git -C %s push -u origin %s)'
                              % (self.ref, for_shell(self.path), self.branch))
        # one more than the limit is asked for: enough to know that there are more, and not a line more is read
        r = self.run('rev-list', '--reverse', '--parents', '--max-count=%d' % (limit + 1), '%s..HEAD' % self.ref)
        rows = [ln.split() for ln in r.stdout.splitlines() if ln.strip()]
        if len(rows) > limit:
            raise PigeonError('more than the %d commits that pigeon looks at one by one wait to be pushed in %s: look at '
                              'them yourself (git -C %s log -p --cc %s..HEAD) and push by hand'
                              % (limit, self.path, for_shell(self.path), self.ref))
        commits: List[Commit] = []
        for row in rows:
            sha, parents = row[0], row[1:]
            raw = self.run('cat-file', 'commit', sha).stdout
            head, _, message = raw.partition('\n\n')
            author = committer = ''
            for ln in head.split('\n'):
                if ln.startswith('author '):
                    author = _email_of(ln)
                elif ln.startswith('committer '):
                    committer = _email_of(ln)
            changes: List[Tuple[str, str, str]] = []
            if len(parents) == 1:                       # a merge or a root commit is refused by its shape alone
                d = self.run('diff-tree', '--no-commit-id', '-r', '--raw', '--no-renames', '-z', sha).stdout.split('\0')
                for i in range(0, len(d) - 1, 2):
                    m = re.match(r':(\d+) (\d+) \S+ \S+ ([A-Z])', d[i])
                    if m:
                        changes.append((m.group(3), d[i + 1], m.group(2)))
            commits.append(Commit(sha, parents, author, committer, message, changes))
        return commits

    def staged_blob_ids(self, paths: List[str]) -> Dict[str, str]:
        """path -> id of the object that the index holds for it (what a commit would store)."""
        out: Dict[str, str] = {}
        for rec in self.run('ls-files', '-s', '-z', '--', *paths).stdout.split('\0'):
            meta, _, path = rec.partition('\t')
            fields = meta.split()
            if path and len(fields) == 3:
                out[path] = fields[1]
        return out

    def committed_blob_ids(self, paths: List[str], ref: str = 'HEAD') -> Dict[str, str]:
        """path -> id of the object that `ref` holds for it: what was really committed (for the paths that are in it)."""
        out: Dict[str, str] = {}
        for rec in self.run('ls-tree', '-z', ref, '--', *paths).stdout.split('\0'):
            meta, _, path = rec.partition('\t')
            fields = meta.split()                      # <mode> <type> <id>
            if path and len(fields) == 3:
                out[path] = fields[2]
        return out

    def hash_raw(self, file: str) -> str:
        """The id git gives the exact bytes of a file: no conversion by .gitattributes, no filter."""
        return self.run('hash-object', '--no-filters', '--', file).stdout.strip()

    # ----------------------------------------------------------------------------------- writing

    @staticmethod
    def _age(folder: Path) -> Optional[float]:
        """Seconds since anything happened to a lock folder; None when it is gone. A folder that cannot be looked at
        counts as young: the waiter waits, and gives up at its own time limit."""
        try:
            return time.time() - folder.stat().st_mtime
        except FileNotFoundError:
            return None
        except OSError:
            return 0.0

    def _break_stale_lock(self, lk: Path, brk: Path) -> bool:
        """Remove a lock that nothing has touched for LOCK_STALE_S. Two waiters that both find it stale must not both
        remove it: the second removal could take the lock that somebody has just made in its place. So removing is
        done by one at a time (whoever makes the folder `brk`), and the age is looked at again under it: a lock that
        was renewed, or released and taken again, meanwhile is left alone. True: the lock is gone, try to take it."""
        try:
            os.mkdir(str(brk))
        except FileExistsError:
            age = self._age(brk)
            if age is not None and age > LOCK_BREAK_STALE_S:        # somebody died while removing a lock
                try:
                    os.rmdir(str(brk))
                except OSError:
                    pass
            return False
        except OSError:
            return False
        try:
            age = self._age(lk)
            if age is None:
                return True
            if age <= LOCK_STALE_S:
                return False
            try:
                os.rmdir(str(lk))
            except OSError:                    # not empty, or not ours to remove: the waiter's own time limit applies
                return False
            print('pigeon: removed a lock that an earlier run left behind (%d s old)' % age, file=sys.stderr, flush=True)
            return True
        finally:
            try:
                os.rmdir(str(brk))
            except OSError:
                pass

    @contextlib.contextmanager
    def lock(self, timeout: float = LOCK_WAIT_S, notice_after: float = 3.0) -> Iterator[None]:
        gitdir = Path(self.run('rev-parse', '--absolute-git-dir').stdout.strip())
        lk = gitdir / 'mail.lock'
        brk = gitdir / 'mail.lock.break'
        waited = 0.0
        told = False
        while True:
            try:
                os.mkdir(str(lk))
                self._lock_dir = lk
                break
            except FileExistsError:
                age = self._age(lk)
                if age is None:                      # released just now: take it
                    continue
                if age > LOCK_STALE_S and self._break_stale_lock(lk, brk):
                    continue
                if waited >= notice_after and not told:
                    told = True              # a command that waits in silence looks hung: say what it waits for
                    print('pigeon: waiting for another pigeon operation on this mailbox (%s). A lock older than %d '
                          'minutes is removed automatically; if no pigeon process is running, `rmdir` it yourself.'
                          % (lk, LOCK_STALE_S // 60), file=sys.stderr, flush=True)
                if waited >= timeout:
                    raise PigeonError('another pigeon operation has held %s for %d s; if none is running, remove that '
                                     'directory' % (lk, int(waited)))
                time.sleep(0.5)
                waited += 0.5
        try:
            yield
        finally:
            self._lock_dir = None
            try:
                os.rmdir(str(lk))
            except OSError:
                pass

    def pull(self) -> None:
        """Pull with rebase. A pull that lost a race with another fetch of the clone (PULL_RACE_SIGNS) is tried again
        after a short pause, PULL_TRIES times in all: git stops that way before it has rebased anything."""
        for attempt in range(1, PULL_TRIES + 1):
            # LC_ALL=C: git's messages are matched (and shown) in English, whatever language it was translated into
            r = self.run('pull', '-q', '--rebase', '--autostash', 'origin', self.head_ref, check=False, timeout=300,
                         env_extra={'LC_ALL': 'C'})
            if r.returncode == 0:
                return
            said = self.said(r)
            if attempt < PULL_TRIES and any(sign in (r.stderr or r.stdout).lower() for sign in PULL_RACE_SIGNS):
                # a little jitter: a fetch loop with a period of about one second would otherwise meet every try at
                # the same point of its cycle
                time.sleep(PULL_RETRY_S * attempt * random.uniform(0.75, 1.25))
                continue
            raise PigeonError('git pull failed: %s' % said[:400])

    def add(self, *paths: str) -> None:
        self.run('add', '--', *paths, conf=NO_CONVERSION)

    def commit_paths(self, message: str, paths: List[str], trailer: str = '') -> None:
        args = ['commit', '-q', '-m', message]
        if trailer:
            args += ['-m', trailer]
        self.run(*(args + ['--'] + paths), conf=NO_CONVERSION)

    def head_moved(self, before: Optional[str]) -> bool:
        """Whether the branch is somewhere else than at `before`. True too when that cannot be told: a commit that may
        exist is treated as one that does."""
        try:
            return self.rev('HEAD') != before
        except PigeonError:
            return True

    def take_back(self, before: Optional[str]) -> bool:
        """Undo the commit(s) made since `before`: the branch goes back to it and the files of those commits are taken
        out of the index again (the work tree is not touched). True only when HEAD can be seen to be at `before`
        afterwards and none of those files is still staged; one that cannot be moved (a hook that holds the branch, a
        read-only .git), or whose files cannot be listed or unstaged, is not reported as undone. What git said when it
        failed stays in `last_take_back_problem`; `last_take_back_undone` says whether the branch did go back (the files
        may be staged still), also when an interrupt or a time limit stopped this half-way. The names are taken literally
        (GIT_LITERAL_PATHSPECS): a file called `:README.md` or `a*b` is that file, not a pathspec."""
        self.last_take_back_problem = ''
        self.last_take_back_undone = False
        if not before:
            self.last_take_back_problem = 'there is no commit to go back to'
            return False
        literal = {'GIT_LITERAL_PATHSPECS': '1'}
        try:
            changed = self.run('diff', '--name-only', '--no-renames', '-z', before, 'HEAD', check=False, env_extra=literal,
                               names=True)
            if changed.returncode != 0:
                # which files those commits put into the index is not known: going back blind could leave them staged
                self.last_take_back_problem = ('git could not list the files of the commit: %s'
                                               % (self.said(changed)[:300] or 'git diff failed'))
                return False
            paths = [p for p in changed.stdout.split('\0') if p]
            r = self.run('reset', '-q', '--soft', before, check=False)
            if self.rev('HEAD') != before:
                self.last_take_back_problem = self.said(r)[:300] or 'git reset failed'
                return False
            self.last_take_back_undone = True
            if paths:
                r2 = self.run('reset', '-q', '--', *paths, check=False, env_extra=literal)
                left = self.run('diff', '--cached', '--name-only', '-z', '--', *paths, check=False, env_extra=literal)
                if r2.returncode != 0 or left.returncode != 0 or left.stdout.strip('\0'):
                    said = (self.said(r2) or self.said(left))[:300]
                    self.last_take_back_problem = ('the files could not be taken out of the index: %s'
                                                   % (said or 'they are still staged'))
                    return False
        except BaseException as ex:                    # a git that timed out, or an interrupt
            said = redact_text(str(ex))[:300] if isinstance(ex, PigeonError) else 'it was interrupted'
            self.last_take_back_problem = said
            if not self.last_take_back_undone:         # git can have moved the branch before it was stopped: look again
                self.last_take_back_undone = not self.head_moved(before)
            if self.last_take_back_undone:
                self.last_take_back_problem = 'the files could not be taken out of the index: %s' % said
            if isinstance(ex, PigeonError):
                return False
            raise
        return True

    def push_with_retry(self, tries: int = 5, verify: Optional[Callable[[], Optional[str]]] = None) -> bool:
        """Pull (rebase) then push, up to `tries` times; PIGEON_PUSH_DELAY seconds (default 3) between tries. Every
        failure is retried, a refusal that will never go away included (that costs a few seconds, nothing else); what git
        said the last time stays in `last_push_problem`, so that the caller can tell the person why it gave up.
        `verify` (what the commits that are about to go out must pass) runs after EVERY pull and just before the push:
        the pull can change what is pushed (a rebase puts the commits on a new base, and hooks run). Its answer, when it
        is not empty, stops everything: PushBlocked, not retried. The branch is named in full, `HEAD:refs/heads/<b>`: a
        tag called like the branch would make the short name ambiguous."""
        delay = float(os.environ.get('PIGEON_PUSH_DELAY', '3'))
        self.last_push_problem = ''
        for i in range(tries):
            try:
                self.pull()
                why = verify() if verify else None
                if why:
                    raise PushBlocked(why)
                r = self.run('push', '-q', 'origin', 'HEAD:%s' % self.head_ref, check=False, timeout=300)
                if r.returncode == 0:
                    self.last_push_problem = ''
                    return True
                self.last_push_problem = self.said(r)
            except PushBlocked:
                raise
            except (PigeonError, OSError) as ex:            # (OSError: a full disk, say, while the commits are looked at)
                self.last_push_problem = str(ex)
            if i + 1 < tries:
                time.sleep(delay)
        return False
