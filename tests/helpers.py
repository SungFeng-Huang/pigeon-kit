"""Shared test helpers: an isolated environment, two parties and a bare repository standing in for GitHub."""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import List, Tuple

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
sys.dont_write_bytecode = True

from pigeon_kit import cli  # noqa: E402

LAUNCHER = str(KIT / 'bin' / 'pigeon')
# for copying the kit: its files only. An installed kit is a git clone, and these tests also run from one.
KIT_FILES = shutil.ignore_patterns('.git', '__pycache__', '*.pyc')

_saved_env = {}
PROXY_VARS = ('http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')


def wait_for(cond, wait=10.0, every=0.1):
    """Poll `cond()` until it is true (returned) or `wait` seconds have passed (False). For everything another process has to do
    first: how long that takes depends on how busy the machine is, and a fixed pause is too short one day."""
    end = time.time() + wait
    while time.time() < end:
        r = cond()
        if r:
            return r
        time.sleep(every)
    return False


def mine(tag: str) -> str:
    """How long a `sleep` runs that a test looks for in the process table: `tag` (a number no other test uses) with the
    pid of this run behind it, so that two runs at the same time neither count nor end each other's."""
    return '%s%07d' % (tag, os.getpid())


def drop_proxy_env() -> None:
    """No proxy variable: a test that talks to 127.0.0.1 must not be sent through the proxy of whoever runs it (`urllib`
    would). Put back by `restore_env`."""
    for k in PROXY_VARS:
        _saved_env.setdefault(k, os.environ.get(k))
        os.environ.pop(k, None)


def isolate_git_env(root: Path) -> None:
    """No global git config, no real HOME, and none of the caller's GIT_* variables (GIT_AUTHOR_EMAIL, GIT_DIR,
    GIT_WORK_TREE, GIT_CONFIG_COUNT ... each one changes what a test measures): tests must not depend on (or touch) the
    developer's setup. No start file for the shells of the tests either (BASH_ENV): it could set HOME back to the real one.
    And an `ssh` that says nothing in front of the real one: that reads ~/.ssh/config of whoever runs the tests, whatever
    HOME says, and a line in there can run a program. Everything is put back by `restore_env`."""
    no_ssh = root / 'no-ssh' / 'ssh'
    no_ssh.parent.mkdir(parents=True, exist_ok=True)
    no_ssh.write_text('#!/bin/sh\nexit 255\n')
    no_ssh.chmod(0o755)
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        _saved_env.setdefault(k, os.environ.pop(k))
    for k, v in (('HOME', str(root / 'home')), ('GIT_CONFIG_GLOBAL', os.devnull), ('GIT_CONFIG_NOSYSTEM', '1'),
                 ('GIT_TERMINAL_PROMPT', '0'), ('PIGEON_PUSH_DELAY', '0'), ('XDG_CONFIG_HOME', str(root / 'xdg')),
                 ('PATH', '%s%s%s' % (no_ssh.parent, os.pathsep, os.environ.get('PATH', os.defpath))),
                 ('GIT_ALLOW_PROTOCOL', 'file')):          # git itself refuses every address that is not a path of this machine
        _saved_env.setdefault(k, os.environ.get(k))
        os.environ[k] = v
    for k in ('PIGEON_HOME', 'PIGEON_ALLOW_INTERNAL', 'PIGEON_POLL', 'PIGEON_SCOPE', 'BASH_ENV', 'ENV'):
        _saved_env.setdefault(k, os.environ.get(k))
        os.environ.pop(k, None)
    drop_proxy_env()                                       # nothing goes out
    (root / 'home').mkdir(parents=True, exist_ok=True)


def restore_env() -> None:
    for k, v in _saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    _saved_env.clear()


def run_cli(home: Path, *args: str) -> Tuple[int, str, str]:
    """Run `pigeon --home <home> args...` in-process; returns (exit code, stdout, stderr)."""
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        try:
            code = cli.main(['--home', str(home)] + list(args))
        except SystemExit as ex:
            code = ex.code if isinstance(ex.code, int) else 2
    return code, o.getvalue(), e.getvalue()


def git(path: Path, *args: str) -> str:
    r = subprocess.run(['git', '-C', str(path)] + list(args), capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError('git %s failed: %s' % (' '.join(args), r.stderr))
    return r.stdout


@contextlib.contextmanager
def kit_copy(tmp: Path, name: str = 'kit-copy', origin: str = '', pushed: bool = False, checkout: bool = True):
    """Run the in-process CLI against a private copy of the kit that is a git checkout of its own, which is what an
    installed kit is (`git clone`, then `checkout` of the commit of the invitation). The copy has one commit that holds
    every file of the kit, so the tests of `verify`, `doctor` and `invite` neither depend on nor disturb the working
    tree. `origin` is the address of a remote called origin (none by default: nothing is ever fetched from it);
    `pushed` makes the commit part of that remote's branch, as it is after `git clone`. `checkout=False` leaves git out:
    the bare files, as somebody has them who copied the folder. (The tests also run from an installed kit, so a test that
    needs one or the other says so: it must not rely on what the working tree happens to be.)"""
    dst = tmp / name
    shutil.copytree(str(KIT), str(dst), ignore=KIT_FILES)
    for args in (('init', '-q', '-b', 'main'), ('add', '-A'),
                 ('-c', 'user.name=kit', '-c', 'user.email=kit@example.invalid', '-c', 'commit.gpgsign=false',
                  'commit', '-q', '-m', 'the kit')) if checkout else ():
        git(dst, *args)
    if origin and checkout:
        git(dst, 'remote', 'add', 'origin', origin)
        if pushed:
            git(dst, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    saved = cli.KIT_DIR
    cli.KIT_DIR = dst
    try:
        yield dst
    finally:
        cli.KIT_DIR = saved


class Party:
    def __init__(self, root: Path, name: str):
        self.name = name
        self.root = root / name
        self.root.mkdir(parents=True, exist_ok=True)
        self.home = self.root / 'pigeon-home'
        self.box = self.root / 'box'

    def run(self, *args: str) -> Tuple[int, str, str]:
        return run_cli(self.home, *args)

    def ok(self, *args: str) -> str:
        code, o, e = self.run(*args)
        if code != 0:
            raise AssertionError('pigeon %s -> %d\nstdout: %s\nstderr: %s' % (' '.join(args), code, o, e))
        return o

    def spawn(self, *args: str) -> 'subprocess.Popen':
        """The real launcher as a separate process (for concurrency tests)."""
        env = dict(os.environ)
        return subprocess.Popen([sys.executable, LAUNCHER, '--home', str(self.home)] + list(args), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def write(self, name: str, text: str) -> str:
        p = self.root / name
        p.write_text(text, encoding='utf-8')
        return str(p)


class MailboxCase(unittest.TestCase):
    """alice (owner) and bob (guest) share demo/hello through a local bare repository."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix='pigeon-test-'))
        isolate_git_env(self.tmp)
        self.bare = self.tmp / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.bare)], check=True)
        self.alice = Party(self.tmp, 'alice')
        self.bob = Party(self.tmp, 'bob')

    def tearDown(self) -> None:
        restore_env()
        shutil.rmtree(str(self.tmp), ignore_errors=True)

    def block_pushes(self) -> None:
        """Reading works and pushing does not: the remote refuses every push (a rejected push, a connection that drops
        right after the pull ...). The clones keep one address for both directions, as a mailbox has."""
        hook = self.bare / 'hooks' / 'pre-receive'
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text('#!/bin/sh\necho "refused by the test" >&2\nexit 1\n', encoding='utf-8')
        hook.chmod(0o755)

    def allow_pushes(self) -> None:
        try:
            (self.bare / 'hooks' / 'pre-receive').unlink()
        except FileNotFoundError:
            pass

    def make_mailbox(self, projects: List[str] = None, bob_extra: Tuple[str, ...] = (), lang: str = '') -> None:
        args = ['create', 'demo', '--me', 'alice', '--other', 'bob', '--dir', str(self.alice.box),
                '--remote', str(self.bare), '--git-email', 'alice@example.invalid', '--id-offset', '+00:00']
        if lang:
            args += ['--lang', lang]
        for p in (projects or ['hello']):
            args += ['--project', p]
        self.alice.ok(*args)
        git(self.alice.box, 'push', '-q', '-u', 'origin', 'main')
        self.bob.ok('join', str(self.bare), '--alias', 'demo', '--me', 'bob', '--dir', str(self.bob.box),
                    '--git-email', 'bob@example.invalid', *bob_extra)
