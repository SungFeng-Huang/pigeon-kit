"""The `pigeon` command line.

  setup     join   create   invite   peers   config   doctor   verify   demo
  mail      new    wait     seen     send    push     projects review-diff   accept
  watcher   sentinel ...    (see `pigeon sentinel -h`)

Exit codes: 0 ok, 1 failure, 2 usage, 3 "already running" / "pushed later", 4 needs a human decision.
"""
from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple

from . import __version__, proc
from .config import (ALIAS_RE, Config, ID_RE, LANGS, PROJECT_RE, Peer, UNNAMED_LANG, all_clone_paths, check_branch, load_config,
                     pigeon_home, project_name_problem)
from .config import state_path_problem as clones_state_problem
from .gitops import Repo, by_its_server, parse_host, rewritten
from .guard import human_size, load_deny, pdf_readers, scan_bytes
from .letters import odd_letter_files, parse_tree, steering_files, unusable_folders
from .mail import (accept_baseline, fetch_problem_note, github_account, identity_problem, is_seen, letter_file, mark_seen,
                   noreply_problem, push_address_problem, push_pending, repo_of, require_clone, review_diff, scan_files,
                   send_letter,
                   split_id, steering_changes, unpushed_problem, unread_letters)
from .texts import text
from .util import (PigeonError, SHORT_NAME_RE, SSH_SCHEMES, address_key, append_text_nofollow, check_plain_path, expand,
                   for_shell, is_ssh_address, odd_character, on_github, one_line, parse_offset, read_id_set, read_json, redact_text,
                   redact_url, repo_url_problem, shown, take_apart, url_may_hold_secret, visible,
                   write_json, write_text_atomic)

KIT_DIR = Path(__file__).resolve().parent.parent
BOOT_STEERING = ('README.md', 'PROTOCOL.md', 'mailbox.json')   # what a freshly created mailbox contains
INVITE_NAME = 'INVITE.md'               # the invitation, when the mailbox itself carries it: `create` puts it there
INVITED_NAME = 'invitation'             # in the state of a mailbox: the commit that carries INVITE.md (made here),
                                        # and the project that this invitation names


def out(msg: str = '') -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def home_of(args: argparse.Namespace) -> Path:
    return pigeon_home(getattr(args, 'home', None))


def cfg_of(args: argparse.Namespace) -> Config:
    return load_config(home_of(args), scope=getattr(args, 'scope', None))


def need_unscoped(cfg: Config, what: str = 'changes the configuration') -> None:
    """A scoped session is refused (exit 4: a person has to decide, in a shell without a scope)."""
    if cfg.scope:
        raise PigeonError('this session is scoped to %s (PIGEON_SCOPE / --scope): this command %s and needs an '
                          'unscoped shell' % (', '.join(cfg.scope), what), code=4)


# ------------------------------------------------------------------------------------------------- templates

def kit_file(*parts: str) -> Path:
    return KIT_DIR.joinpath(*parts)


def paper(lang: str, *parts: str) -> Path:
    """A text of the kit in one of LANGS. The English ones are at the top of the kit, and the version of each in another
    language is at the same place under a folder of that name (`zh-TW/`)."""
    return kit_file(*parts) if lang == LANGS[0] else kit_file(lang, *parts)


def mailbox_lang(manifest: Dict[str, Any]) -> Optional[str]:
    """The language that a mailbox was made in, from its mailbox.json: its README, its PROTOCOL and its invitation. `create`
    writes it there; a mailbox without the entry is from before that, and Chinese. None: one that this kit does not have,
    or no mailbox.json to go by."""
    lang = manifest.get('lang', UNNAMED_LANG) if manifest else None
    return lang if lang in LANGS else None


def default_clone(alias: str) -> Path:
    """Where a mailbox is kept when no `--dir` says so: in the folder `pigeon` next to the kit. A person chooses one place,
    the one where the kit is installed (a home folder can be small), and the mailboxes, which are what grows, follow it."""
    place, home = KIT_DIR.parent, expand('~')
    try:
        if place.samefile(home):
            place = home            # spelled as $HOME: what a home folder resolves to can differ from machine to machine
    except OSError:
        pass
    return place / 'pigeon' / alias


def unusable(folder: Path, e: OSError) -> PigeonError:
    """The place of a clone is the user's choice, so it may be one they cannot use: not a crash, but a reason and a way out."""
    return PigeonError('cannot use the folder %s (%s): choose another place with --dir' % (folder, e.strerror or e))


def holds_something(folder: Path) -> bool:
    try:
        return folder.exists() and any(folder.iterdir())
    except OSError as e:
        raise unusable(folder, e)


def make_folder(folder: Path) -> bool:
    """The folder of a new mailbox. Every level that is not there yet is made 0700, and says so itself: on a shared disk the
    folder above can have default access lists, and where it has them the umask does not count. The answer is whether this run
    made the folder: an empty one can be there already."""
    try:
        for level in reversed([p for p in folder.parents if not p.exists()]):
            level.mkdir(mode=0o700, exist_ok=True)
        try:
            folder.mkdir(mode=0o700)
            return True
        except FileExistsError:
            if any(folder.iterdir()):                              # empty when the caller looked: another run was faster
                raise
        if not os.access(str(folder), os.W_OK | os.X_OK):          # there already, but closed: git would blame the invitation
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return False
    except OSError as e:
        raise unusable(folder, e)


@contextlib.contextmanager
def filling(folder: Path) -> Iterator[None]:
    """A new clone is made in `folder`. When that fails nothing half-made stays in the way (git itself leaves a clone whose
    files did not fit on the disk): the same command can be typed again. A folder that was there before is only emptied."""
    made = make_folder(folder)
    try:
        yield
    except BaseException:
        with contextlib.suppress(OSError):
            for p in [folder] if made else list(folder.iterdir()):
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(str(p), ignore_errors=True)
                else:
                    p.unlink()
        raise


def ensure_deny(cfg: Config) -> Path:
    p = cfg.deny_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        src = paper(cfg.language, 'templates', 'deny.example.txt')
        shutil.copyfile(str(src), str(p))
        out(text(cfg.language, 'deny_made', path=p))
    return p


def local_offset_str() -> str:
    off = time.localtime().tm_gmtoff or 0
    sign = '+' if off >= 0 else '-'
    off = abs(off)
    return '%s%02d:%02d' % (sign, off // 3600, (off % 3600) // 60)


# ------------------------------------------------------------------------------------------------ peers add

def read_manifest(repo: Repo, ref: Optional[str] = None) -> Dict[str, Any]:
    """mailbox.json as the repository has it at `ref` (default: the last fetched state of the mailbox's branch), size
    capped; {} when there is none or it is not a JSON object. The file in the working tree is never read: what is
    checked and recorded is what the other side pushed, not what a link in that folder points to."""
    ref = ref or repo.ref
    if not repo.exists_in('mailbox.json', ref):
        return {}
    try:
        m = json.loads(repo.show('mailbox.json', ref).decode('utf-8-sig'))
    except (ValueError, RecursionError):                    # (not JSON; or JSON in JSON in JSON ..., more than Python can read)
        return {}
    return m if isinstance(m, dict) else {}


def manifest_of(clone: Path) -> Dict[str, Any]:
    """The mailbox.json that belongs to the commit this clone is at ({}: not there / not readable)."""
    try:
        return read_manifest(Repo(clone), 'HEAD')
    except PigeonError:
        return {}


def manifest_offset(clone: Path) -> Optional[str]:
    """The id_offset the mailbox itself declares in its mailbox.json (None: not there / not readable)."""
    off = manifest_of(clone).get('id_offset')
    return off if isinstance(off, str) and off else None


def state_path_problem(cfg: Config, clone: Path, path: Path) -> Optional[str]:
    """Why a seen file or a baseline folder must not be where it is (None: it is fine). pigeon's own state, what you have
    read and what you reviewed, belongs outside every mailbox clone: what the other side pushes could replace it, or
    put a link at its name."""
    return clones_state_problem(list(all_clone_paths(cfg.home)) + [clone], path)


def state_places_problem(cfg: Config, peer: Peer) -> Optional[str]:
    """Why the state of this peer (its folder, the seen file, the baseline folder: where the configuration puts them, or
    where the home puts them when it says nothing) must not, or cannot, be where it is, or None. `--home` inside a mailbox
    clone would put all of it there. Looked at before anything is made: a refusal must not leave a clone behind."""
    for label, where in (('state folder', peer.state_dir), ('seen file', peer.seen_path),
                         ('baseline folder', peer.baseline_path)):
        why = state_path_problem(cfg, peer.clone, where)
        if why:
            return 'the %s: %s' % (label, why)
        there = where.parent if label == 'seen file' else where
        while not os.path.lexists(str(there)) and there != there.parent:
            there = there.parent
        if not os.path.isdir(str(there)):
            return 'the %s: %s is in the way (it is not a folder)' % (label, there)
    if os.path.islink(str(peer.seen_path)) or os.path.isdir(str(peer.seen_path)):
        return 'the seen file: %s is a link or a folder, not a file' % peer.seen_path
    for name in ('reviewed.sha256', 'reviewed.commit'):
        there = peer.baseline_path / name
        if os.path.isdir(str(there)) and not os.path.islink(str(there)):
            return 'the baseline folder: %s is in the way (it is a folder, not a file)' % there
    return None


def every_clone(cfg: Config, peer: Peer) -> List[Path]:
    """Every mailbox clone of this home, and the one of `peer` (which may not be in the configuration yet): none of them
    may hold pigeon's own state, whichever peer the state belongs to."""
    return list(all_clone_paths(cfg.home)) + [peer.clone]


def peer_from_args(cfg: Config, a: argparse.Namespace, clone: Path, previous: Optional[Peer] = None) -> Peer:
    """A Peer from command-line options. An option that was not given keeps the value of `previous` (the peer being
    replaced by `peers add --force`), else its default; the id offset defaults to the one the mailbox declares, so a
    re-registration can never silently change how letter ids are written."""
    def given(name: str, default: Any) -> Any:
        v = getattr(a, name, None)
        if v:
            return v
        return getattr(previous, name) if previous is not None else default

    def path_or_none(name: str) -> Optional[Path]:
        v = getattr(a, name, None)
        if v:
            return expand(v)
        return getattr(previous, name) if previous is not None else None

    offset = (getattr(a, 'id_offset', None) or (previous.id_offset if previous is not None else None)
              or manifest_offset(clone) or '+00:00')
    p = Peer(alias=a.alias, clone=clone, me=a.me, other=a.other, role=a.role, branch=given('branch', 'main'),
             id_offset=offset, require_noreply=given('require_noreply', 'auto'),
             seen=path_or_none('seen'), baseline_dir=path_or_none('baseline_dir'), deny=path_or_none('deny'),
             trailer=given('trailer', ''))
    if previous is not None:
        p.max_bytes, p.notify = previous.max_bytes, previous.notify
    p.state_dir = cfg.state_dir(p.alias)
    return p


def cmd_peers(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    sub = a.peers_cmd or 'list'
    if sub != 'list':
        need_unscoped(cfg)
    if sub == 'list':
        if not cfg.peers:
            out(text(cfg.language, 'no_peers'))
            return 0
        for alias, p in sorted(cfg.peers.items()):
            out('%-14s me=%s other=%s role=%s branch=%s clone=%s' % (alias, p.me, p.other, p.role, p.branch, p.clone))
        return 0
    if sub == 'add':
        clone = expand(a.clone)
        if not (clone / '.git').exists():
            raise PigeonError('%s is not a git clone' % clone)
        previous = cfg.peers.get(a.alias) if a.force else None
        for label, given in (('--seen', a.seen), ('--baseline-dir', a.baseline_dir)):
            why = state_path_problem(cfg, clone, expand(given)) if given else None
            if why:
                raise PigeonError('%s: %s' % (label, why))
        peer = peer_from_args(cfg, a, clone, previous=previous)
        cfg.add_peer(peer, replace=a.force)
        cfg.lang = cfg.lang or mailbox_lang(manifest_of(clone)) or LANGS[0]     # none set yet: that of the first mailbox
        cfg.save()
        out('%s peer %s (clone %s, id offset %s)' % ('updated' if previous is not None else 'added', peer.alias, clone,
                                                    peer.id_offset))
        return 0
    if sub == 'set':
        from . import notify as notifymod
        p = cfg.peer(a.alias)
        changed = []
        if a.deny:
            f = expand(a.deny)
            if not f.is_file():
                raise PigeonError('deny file not found: %s (an empty file with comments is fine)' % f)
            p.deny = f
            changed.append('deny')
        if a.no_deny:
            p.deny = None
            changed.append('deny removed')
        if a.notify is not None:
            try:
                val = json.loads(a.notify)
            except ValueError:
                raise PigeonError('--notify must be JSON, e.g. \'{"command": ["notify-send", "pigeon", "{message}"]}\'', code=2)
            if not isinstance(val, dict) or not notifymod.configured(val):
                raise PigeonError('--notify needs {"command": [...]} or {"webhook": {...}} (see PLAYBOOK.md, section 7)',
                                  code=2)
            p.notify = val
            changed.append('notify')
        if a.no_notify:
            p.notify = None
            changed.append('notify removed (the global channel applies)')
        if a.trailer is not None:
            p.trailer = a.trailer
            changed.append('trailer')
        if a.require_noreply:
            p.require_noreply = a.require_noreply
            changed.append('require_noreply')
        if a.max_bytes is not None:
            p.max_bytes = a.max_bytes
            changed.append('max_bytes %d' % a.max_bytes)
        if not changed:
            raise PigeonError('nothing to change: give --deny FILE / --no-deny, --notify JSON / --no-notify, --trailer '
                              'TEXT, --require-noreply auto|yes|no or --max-bytes N', code=2)
        p.validate()
        cfg.save()
        out('peer %s: %s' % (p.alias, ', '.join(changed)))
        if a.max_bytes is not None and a.max_bytes > 100_000_000:
            out('note: GitHub refuses single files over 100 MB, whatever this limit says')
        return 0
    if sub == 'remove':
        cfg.peer(a.alias)
        del cfg.peers[a.alias]
        if cfg.default_peer == a.alias:
            cfg.default_peer = None
        cfg.save()
        out('removed peer %s from the config (the clone and its state files were left in place)' % a.alias)
        return 0
    raise PigeonError('unknown peers command')


# ----------------------------------------------------------------------------------------------------- join

def derive_alias(url: str) -> str:
    base = url.rstrip('/').rsplit('/', 1)[-1].rsplit(':', 1)[-1]
    if base.endswith('.git'):
        base = base[:-4]
    base = re.sub(r'[^A-Za-z0-9_-]', '-', base).strip('-_')[:30]
    return base or 'mailbox'


def no_links(repo: Repo) -> None:
    """A symbolic link that the other side pushes is checked out as a plain file in this clone, never as a link: a link
    could point at any file of this machine, and letters are written into this folder."""
    repo.run('config', 'core.symlinks', 'false')


def identity_settings(me: str, repo: Repo, git_name: Optional[str], git_email: Optional[str]) -> Dict[str, str]:
    """The git settings that give a clone the commit identity it is to have: what was asked for, and where git has nothing
    yet, the name of this side and an address that lets sending work (on GitHub the noreply check forces a real one)."""
    want = {key: v for key, v in (('user.name', git_name), ('user.email', git_email)) if v}
    for key, v in (('user.name', me), ('user.email', '%s@localhost' % me)):
        if key not in want and not repo.config_get(key):
            want[key] = v
    return want


def set_identity(repo: Repo, settings: Dict[str, str], check: bool = True) -> None:
    """Write these settings into the clone's own git configuration (an empty value: take the setting out)."""
    for key, value in settings.items():
        repo.run('config', '--local', *((key, value) if value else ('--unset-all', key)), check=check)


CLONE_TIMEOUT_S = 900


def clone_repo(url: str, dest: Path) -> None:
    """`git clone` of the address from the invitation. The address follows `--`, so it can never be taken for an
    option; symbolic links of the other side are not made into links from the first checkout on; git never waits for
    a password on a terminal; and a clone that hangs is stopped."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    try:
        r = subprocess.run(['git', 'clone', '-q', '-c', 'core.symlinks=false', '--', url, str(dest)], text=True,
                           errors='replace', env=env, timeout=CLONE_TIMEOUT_S, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)          # captured: git prints the address, and an address can hold a token
    except subprocess.TimeoutExpired:
        raise PigeonError('git clone did not finish in %d minutes; check the network and the repository address'
                          % (CLONE_TIMEOUT_S // 60))
    except FileNotFoundError:
        raise PigeonError('git is not installed (or not on PATH)')
    if r.returncode != 0:
        said = redact_text(r.stderr or r.stdout or '', [url, rewritten(url, dest)])
        said = ' / '.join(ln.strip() for ln in said.splitlines() if ln.strip())
        raise PigeonError('git clone failed. The invitation must be accepted, `git clone` must work without a password prompt '
                          '(SSH key, or `gh auth login`), and there must be room on the disk.%s'
                          % ('\n  git said: ' + shown(said, 300) if said else ''))


def signature(me: Optional[str], git_email: Optional[str], command: str) -> str:
    """The name this side signs its letters with: what --me says, else the GitHub account name in the noreply address of
    --git-email. That address is in every commit, so the name tells the other side nothing new. An ordinary address is
    never made into a name: it would be in every letter, for good."""
    if me is not None:
        if not ID_RE.match(me):
            raise PigeonError('bad --me %r (English letters, digits, _ and -; at most 39 characters)' % me)
        return me
    name = github_account(git_email)
    if name is None:
        raise PigeonError('blocked: %s, so pigeon does not know what name to sign your letters with. Run the same `%s` '
                          'command again with --git-email "<id>+<github-name>@users.noreply.github.com" (your address is '
                          'listed at https://github.com/settings/emails): the name is taken from it. For a mailbox that is '
                          'not on GitHub, or to sign with another name, add --me <name>.'
                          % ('--git-email %r is not a GitHub noreply address' % git_email if git_email else
                             'there is no --git-email', command), code=4)
    return name


def side_of(name: str, owner: str, guest: str) -> Optional[str]:
    """'owner' or 'guest': whose name in mailbox.json this is (None: neither's). Upper and lower case make no difference,
    as in GitHub's account names, unless the two names differ in nothing else."""
    sides = (('owner', owner), ('guest', guest))
    same = ([side for side, v in sides if v == name] or [side for side, v in sides if v.lower() == name.lower()])
    return same[0] if len(same) == 1 else None


def maker(repo: Repo, ref: str) -> Optional[str]:
    """The GitHub account with whose address the mailbox was made: the author of the first commit with a mailbox.json."""
    said = repo.run('rev-list', '--reverse', '--format=%ae', ref, '--', 'mailbox.json').stdout.splitlines()
    return github_account(said[1]) if len(said) > 1 else None                  # said[0] is `commit <sha>`


def cmd_join(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    need_unscoped(cfg)
    me = signature(a.me, a.git_email, 'pigeon join')
    problem = repo_url_problem(a.repo)
    if problem:
        raise PigeonError(problem)
    alias = a.alias or derive_alias(a.repo)
    if not ALIAS_RE.match(alias):            # before it becomes part of a path: `--alias ../x` must stay in its folder
        raise PigeonError('bad alias %r (English letters, digits, _ and -; at most 31 characters)' % alias)
    if a.branch:
        check_branch(a.branch)
    if alias in cfg.peers and not a.force:
        raise PigeonError('peer %r already exists (use --alias <other name>, or --force to replace it)' % alias)
    clone = expand(a.dir) if a.dir else default_clone(alias)
    planned = Peer(alias=alias, clone=clone, me=me, other=a.other or '', role=a.role or 'guest', state_dir=cfg.state_dir(alias))
    early = state_places_problem(cfg, planned)       # before the clone is made: `--home` inside `--dir`, a link at `seen`
    if early:
        raise PigeonError("refusing to keep pigeon's own state there: " + early)
    if holds_something(clone):
        repo = Repo(clone, a.branch or 'main')
        if not repo.is_repo():
            raise PigeonError('%s exists and is not a git clone; pick another --dir' % clone)
        have = [repo.given_url(), repo.remote_url()]           # as it was given, and what the rules of git here make of it
        if re.sub(r'\.git$', '', a.repo.rstrip('/')) not in [re.sub(r'\.git$', '', u.rstrip('/')) for u in have]:
            raise PigeonError('%s is a clone of %s, not of %s; pick another --dir'
                              % (clone, redact_url(have[0]) or '(no remote)', redact_url(a.repo)))
        out('reusing the existing clone %s' % clone)
    else:
        with filling(clone):                     # an unusable place is refused before anything is said about the network
            out('cloning %s ...' % redact_url(a.repo))
            clone_repo(a.repo, clone)
    branch = a.branch
    repo = Repo(clone, branch or 'main')
    if not branch:
        branch = repo.current_branch() or 'main'
        check_branch(branch)
        repo = Repo(clone, branch)
    no_links(repo)
    problem = identity_problem(repo, a.require_noreply or 'auto', alias, clone, rerun='pigeon join',
                               conf=identity_settings(me, repo, a.git_name, a.git_email))
    if problem:
        raise PigeonError('blocked: ' + problem, code=4)
    if not repo.fetch():
        raise PigeonError('git fetch failed in %s%s' % (clone, fetch_problem_note(repo)))
    cfg = cfg_of(a)                     # the network can have taken minutes: what another shell has set meanwhile stays
    head = repo.rev(repo.ref)           # everything below is read from this one commit: what is shown is what is recorded
    if not head:
        raise PigeonError('there is no %s in %s: is --branch right, and does the repository have a first commit?'
                          % (repo.ref, clone))
    manifest = read_manifest(repo, head)
    # (a name that is not one, from a file the other side wrote, is not repeated in a command that somebody pastes)
    owner, guest = (v if isinstance(v, str) and ID_RE.match(v) else None
                    for v in (manifest.get('owner'), manifest.get('guest')))
    role, other = a.role, a.other
    if owner and guest and owner != guest and not (a.role or a.other):
        role, why = side_of(me, owner, guest), None
        if role is None:
            why = ('--me %s is neither. Run' % me if a.me else
                   '%s, the GitHub account in your --git-email, is neither. If that address is mistyped, correct it; '
                   'otherwise run' % me)
        elif not a.me:
            # The owner chooses both names, and one of them can happen to be the GitHub account of the other side: the name is
            # enough only when the account that made the mailbox is known and agrees.
            made_by = (maker(repo, head) or '').lower()
            if not made_by or (role == 'owner') != (made_by == me.lower()):
                why = '%s, the GitHub account in your --git-email, does not tell which of them you are. Run' % me
        if why:
            raise PigeonError('mailbox.json names %s (owner) and %s (guest), and %s the same command again with --me %s if '
                             'you were invited, or with --me %s if this mailbox is your own.'
                             % (owner, guest, why, guest, owner))
        me, other = (owner, guest) if role == 'owner' else (guest, owner)       # spelled as in mailbox.json
    if not role or not other:
        raise PigeonError('this repository has no mailbox.json that names the two parties: add --role owner|guest '
                         'and --other <the name the other side signs with>')
    declared = manifest.get('id_offset')
    offset = a.id_offset or (declared if isinstance(declared, str) else None) or '+00:00'
    parse_offset(offset)
    ns = argparse.Namespace(alias=alias, me=me, other=other, role=role, branch=branch, id_offset=offset,
                            require_noreply=a.require_noreply, seen=None, baseline_dir=None, deny=None,
                            trailer=a.trailer)
    peer = peer_from_args(cfg, ns, clone)
    peer.validate()
    why = state_places_problem(cfg, peer)            # before the state folder and the seen file are made
    if why:
        raise PigeonError("refusing to keep pigeon's own state there: " + why)
    paths = repo.ls_tree(head)
    # What is set stays: an invitation can name a language (--lang), and it is not the other side that decides what I read.
    lang = cfg.lang or a.lang or mailbox_lang(manifest) or LANGS[0]
    extra = [p for p in steering_files(paths) if p not in BOOT_STEERING]
    odd = nonstandard_boot_files(repo, paths, manifest, head)
    review_file = join_review_path(repo)
    if extra or odd:
        # What a person is asked to read, and what is recorded as read, must be the same files: a digest of them is kept
        # when they are shown, and the run with --accept-steering records them only if they still have that digest.
        digest = review_digest(repo, head, extra + odd)
        shown_before = read_join_review(review_file)
        changed_since = a.accept_steering and shown_before is not None and shown_before != digest
        never_shown = a.accept_steering and shown_before is None
        if not a.accept_steering or changed_since or never_shown:
            if changed_since:
                out(text(lang, 'steer_changed'))
            elif never_shown:
                out(text(lang, 'steer_unseen'))
            out(text(lang, 'steer_head'))
            for p in extra:
                out('  ' + shown(p, 200))
            for p in odd:
                out('  %s   %s' % (shown(p, 200), text(lang, 'steer_odd')))
            out(text(lang, 'steer_foot', clone=for_shell(clone), commit=head))
            write_text_atomic(review_file, json.dumps({'commit': head, 'digest': digest}) + '\n')
            return 4
    cfg.add_peer(peer, replace=a.force)
    cfg.lang = lang
    ensure_deny(cfg)
    peer.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    append_text_nofollow(peer.seen_path, '')
    short, n = accept_baseline(peer, repo, commit=head, clones=every_clone(cfg, peer))
    # The identity is written last, and put back when something still fails: a `join` that stops leaves nothing of a mistyped
    # address in the clone, which may be a mailbox that is in use.
    settings = identity_settings(me, repo, a.git_name, a.git_email)
    before = {key: repo.run('config', '--local', '--get', key, check=False).stdout.rstrip('\n') for key in settings}
    try:
        set_identity(repo, settings)
        if repo.identity() != repo.identity(settings):              # not the one that was checked above
            raise PigeonError('blocked: another git setting wins over the identity that `join` writes into the clone. '
                             "`git -C %s config --show-origin --get-regexp 'email$'` shows where it is: take it out, then run "
                             'the same `pigeon join` command again.' % for_shell(clone), code=4)
        cfg.save()
    except BaseException:
        set_identity(repo, before, check=False)
        raise
    try:
        os.unlink(str(review_file))
    except OSError:
        pass
    out(text(lang, 'joined', alias=alias, me=peer.me, outgoing=peer.outgoing, incoming=peer.incoming, n=n, commit=short))
    if a.lang and a.lang != lang:
        out(text(lang, 'lang_stays', own=text(lang, 'name_' + lang), other=text(lang, 'name_' + a.lang), code=a.lang))
    out(text(lang, 'join_next', doc=paper(lang, 'ONBOARDING.md')))
    return 0


# --------------------------------------------------------------------------------------------------- create

TEMPLATE_FIELD_RE = re.compile(r'\{\{([a-z_0-9]+)\}\}')


def render_template(text: str, **kv: str) -> str:
    """Fill the {{name}} fields in ONE pass over the template: what was put in is never looked at again (an address
    with "{{project}}" in it stays as it is, and cannot bring another field's value into the text)."""
    return TEMPLATE_FIELD_RE.sub(lambda m: kv[m.group(1)] if m.group(1) in kv else m.group(0), text)


MANIFEST_KEYS = ('protocol', 'name', 'owner', 'guest', 'id_offset', 'branch', 'created', 'lang')   # what `create` writes


def join_review_path(repo: Repo) -> Path:
    """Where `join` keeps what it showed for review: inside the git directory, which is never part of what is pulled."""
    return Path(repo.run('rev-parse', '--absolute-git-dir').stdout.strip()) / 'pigeon-join-review'


def review_digest(repo: Repo, ref: str, names: List[str]) -> str:
    """One digest of the files (names and contents, as they are at `ref`) that a person is asked to read."""
    h = hashlib.sha256()
    for name in sorted(set(names)):
        try:
            d = repo.blob_sha256(name, ref)
        except PigeonError:
            d = 'unreadable'
        h.update(('%s  %s\n' % (d, name)).encode('utf-8', 'replace'))
    return h.hexdigest()


def read_join_review(path: Path) -> Optional[str]:
    j = read_json(path, None)
    d = j.get('digest') if isinstance(j, dict) else None
    return d if isinstance(d, str) else None


def nonstandard_boot_files(repo: Repo, paths: List[str], manifest: Any, ref: Optional[str] = None) -> List[str]:
    """Of README.md, PROTOCOL.md and mailbox.json (the files a freshly created mailbox has, which `join` records as
    reviewed without asking), those that are not exactly what this kit's `create` would have written. A mailbox
    made by another version of the kit, or edited by somebody, shows up here and is read by a person first."""
    odd = []
    manifest = manifest if isinstance(manifest, dict) else {}
    lang = mailbox_lang(manifest)
    for name in ('README.md', 'PROTOCOL.md'):
        if name not in paths:
            continue
        try:
            have = repo.show(name, ref)
        except PigeonError:                                 # unreadable, or far larger than any such file: look at it
            odd.append(name)
            continue
        if lang is None:
            want = None
        elif name == 'PROTOCOL.md':
            src = paper(lang, 'PROTOCOL.md')
            want = src.read_bytes() if src.is_file() else None
        else:
            tpl = paper(lang, 'templates', 'mailbox-repo', 'README.md')
            kv = {'owner': manifest.get('owner'), 'guest': manifest.get('guest'), 'name': manifest.get('name'),
                  'offset': manifest.get('id_offset')}
            ok = tpl.is_file() and all(isinstance(v, str) for v in kv.values())
            want = render_template(tpl.read_text(encoding='utf-8'), **kv).encode('utf-8') if ok else None
        if want is None or have != want:
            odd.append(name)
    if 'mailbox.json' in paths and (set(manifest) - set(MANIFEST_KEYS) or lang is None
                                    or not all(isinstance(v, (str, int)) for v in manifest.values())):
        odd.append('mailbox.json')
    return odd


def make_mailbox(cfg: Config, a: argparse.Namespace, peer: Peer, projects: List[str],
                 offset: str) -> Tuple[Optional['InMailbox'], 'NoInvitation']:
    """The new mailbox itself: its files, one commit, and the settings that know it. Returns where its invitation is
    (None: it carries none) and why it carries none."""
    clone = peer.clone
    r = subprocess.run(['git', '-C', str(clone), 'init', '-q', '-b', a.branch or 'main'], capture_output=True, text=True)
    if r.returncode != 0:
        raise PigeonError('git init failed: %s' % r.stderr.strip()[:200])
    lang = a.lang or cfg.language
    manifest = {'protocol': 1, 'name': a.alias, 'owner': a.me, 'guest': a.other, 'id_offset': offset,
                'branch': a.branch or 'main', 'created': time.strftime('%Y-%m-%d'), 'lang': lang}
    (clone / 'mailbox.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    readme = paper(lang, 'templates', 'mailbox-repo', 'README.md').read_text(encoding='utf-8')
    kv = dict(owner=a.me, guest=a.other, name=a.alias, offset=offset)
    (clone / 'README.md').write_text(render_template(readme, **kv), encoding='utf-8')
    shutil.copyfile(str(paper(lang, 'PROTOCOL.md')), str(clone / 'PROTOCOL.md'))
    shutil.copyfile(str(kit_file('templates', 'mailbox-repo', 'gitignore')), str(clone / '.gitignore'))
    for p in projects:
        for sub in ('outbox', 'inbox', 'files'):
            (clone / p / sub).mkdir(parents=True, exist_ok=True)
            (clone / p / sub / '.gitkeep').write_text('', encoding='utf-8')
    repo = Repo(clone, peer.branch)
    no_links(repo)
    set_identity(repo, identity_settings(peer.me, repo, a.git_name, a.git_email))
    if a.remote:
        repo.run('remote', 'add', 'origin', a.remote)
    problem = noreply_problem(peer, repo, rerun='pigeon create')
    if problem:
        raise PigeonError('blocked: ' + problem, code=4)
    letter, name, no_invitation = invitation_for_the_mailbox(cfg, peer, repo, lang, projects) if a.remote else \
        (None, '', NoInvitation('no_invite_remote', []))
    if letter is not None:
        (clone / INVITE_NAME).write_text(letter, encoding='utf-8')
    repo.run('add', '-A')
    repo.run('commit', '-q', '-m', 'create mailbox %s' % a.alias)
    where = None
    if letter is not None:
        # what was checked is the text; what the other side reads is what git put into the commit
        if first_commit_carries(repo, letter):
            where = InMailbox(name, repo.rev('HEAD') or '')
        else:
            without_invitation(repo, clone)
            no_invitation = NoInvitation('no_invite_git', [])
    only_what_was_written(repo, projects, carries=where is not None)
    cfg.add_peer(peer, replace=a.force)
    cfg.lang = cfg.language                                 # (`--lang` is for this mailbox: it does not choose what I read)
    ensure_deny(cfg)
    peer.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    append_text_nofollow(peer.seen_path, '')
    # baseline from the local commit: nothing has been fetched yet, the files are our own
    paths = repo.ls_tree('HEAD')
    base_dir = peer.baseline_path
    base_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_text_atomic(base_dir / 'reviewed.sha256', ''.join(
        '%s %s\n' % (repo.blob_sha256(p, 'HEAD'), p) for p in steering_files(paths)))
    write_text_atomic(base_dir / 'reviewed.commit', (repo.rev('HEAD') or '') + '\n')
    cfg.save()
    try:                                                    # (after the settings: a mailbox that was not made leaves no note)
        if where is not None:                               # so that `invite` can say the sentence again
            write_text_atomic(peer.state_dir / INVITED_NAME, '%s %s\n' % (where.commit, projects[0]))
        else:                                               # (a mailbox of this name that was here before)
            (peer.state_dir / INVITED_NAME).unlink()
    except OSError:                                         # no note: `invite` prints the text and no sentence
        pass
    return where, no_invitation


def cmd_create(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    need_unscoped(cfg)
    if not ALIAS_RE.match(a.alias):
        raise PigeonError('bad alias %r' % a.alias)
    if a.alias in cfg.peers and not a.force:
        raise PigeonError('peer %r already exists' % a.alias)
    if not ID_RE.match(a.other):
        raise PigeonError('bad --other %r: the GitHub account name of the person you invite, or another short name for them '
                          '(English letters, digits, _ and -; at most 39 characters). It is in every letter, for good: not an '
                          'e-mail address.' % a.other)
    a.me = signature(a.me, a.git_email, 'pigeon create')
    if a.me.lower() == a.other.lower():
        raise PigeonError('both sides would sign as %s: --other is the GitHub account of the person you invite. (To try both '
                          'sides on your own, give one of them another name with --me or --other.)' % a.me)
    check_branch(a.branch or 'main')
    r = subprocess.run(['git', 'check-ref-format', '--branch', a.branch or 'main'], capture_output=True, text=True)
    if r.returncode != 0:                           # git has the last word on a branch name, before anything is made
        raise PigeonError('bad branch name %r: git does not accept it' % (a.branch or 'main'))
    if a.remote:
        problem = repo_url_problem(a.remote)
        if problem:
            raise PigeonError('--remote: ' + problem)
        if url_may_hold_secret(a.remote):
            raise PigeonError('--remote contains a user name and password or a token. Anybody who reads the invitation, '
                              'the git configuration or a pasted `pigeon doctor` would get it: use an SSH address '
                              '(git@github.com:owner/repo.git), or an https address without credentials and a git '
                              'credential helper.')
    clone = expand(a.dir) if a.dir else default_clone(a.alias)
    if holds_something(clone):
        raise PigeonError('%s already exists and is not empty' % clone)
    offset = a.id_offset or local_offset_str()
    parse_offset(offset)
    projects = a.project or ['first-project']
    for p in projects:
        problem = project_name_problem(p)
        if problem:
            raise PigeonError(problem)
    ns = argparse.Namespace(alias=a.alias, me=a.me, other=a.other, role='owner', branch=a.branch or 'main',
                            id_offset=offset, require_noreply=a.require_noreply, seen=None, baseline_dir=None,
                            deny=None, trailer=a.trailer)
    peer = peer_from_args(cfg, ns, clone)
    peer.validate()              # before anything is made: a bad --trailer, say, must not leave a half-made clone behind
    why = state_places_problem(cfg, peer)
    if why:
        raise PigeonError("refusing to keep pigeon's own state there: " + why)
    with filling(clone):
        where, no_invitation = make_mailbox(cfg, a, peer, projects, offset)
    lang = cfg.language
    out(text(lang, 'created', alias=a.alias, clone=clone, me=a.me, other=a.other, projects=', '.join(projects)))
    out(text(lang, 'create_next' if a.remote else 'create_next_no_remote', clone=for_shell(clone), branch=peer.branch,
             suggested=('%s-%s' % (a.me, a.other)).lower()))      # named after the two sides, owner first
    if where is None:
        out(text(lang, 'create_then_print', alias=a.alias, why=text(lang, no_invitation.why)))
        for note in no_invitation.warnings:
            warn('warning: ' + note)
    else:                                # (what the other side is told is in the language of the mailbox: they read it)
        out(text(lang, 'create_then', sentence=sentence_for(a.lang or lang, where)))
    return 0


def is_network_address(url: str) -> bool:
    """An address another machine can use to clone (not a path on this one)."""
    at = take_apart(url)
    return bool(at.host) and at.scheme in ('http', 'https', 'git') + SSH_SCHEMES


def kit_url_problem(url: str) -> Optional[str]:
    """Why the address of the kit cannot go into an invitation (None: it can). The invitation is a text that is pasted
    around, and the address stands in a command that the other side runs."""
    odd = odd_character(url)
    markup = re.search(r'[<>`]', url)                     # the invitation is read as text: no tag, no quote of code
    if odd or markup or len(url) > 300:
        return ('one line of plain text of at most 300 characters (the git address the other side clones the kit from), '
                'without a line break or another invisible character, and without < > or a backtick%s'
                % (' (found U+%04X at position %d)' % (ord(odd[1]), odd[0]) if odd else
                   ' (found %r at position %d)' % (markup.group(0), markup.start()) if markup else ''))
    problem = repo_url_problem(url)
    if problem:
        return problem
    if url_may_hold_secret(url):
        return ('it contains a user name and a password or a token, and the invitation would pass them on to the other '
                'party. Use an address without credentials.')
    if not is_network_address(url) and not url.startswith('file:///'):
        return ('the invitation puts it into a `git clone` command, so it has to be an address that the other side can '
                'clone: https://..., ssh://..., git@host:path, or file:///... for a repository on a disk that both of you '
                'reach (not the bare path: git would then copy the files as they are, without checking them against the '
                'commit)')
    return None


def works_elsewhere(url: str) -> bool:
    """Whether another machine can use this address, as far as one can see: it leads over the network, nothing in it has to
    stay here, and the server is not called by a short name (that one is known to this machine or this network)."""
    return (is_network_address(url) and not SHORT_NAME_RE.match(parse_host(url) or '-') and not url_may_hold_secret(url)
            and not odd_character(url) and not repo_url_problem(url))


def one_repository(a: str, b: str) -> bool:
    """Whether two addresses lead to one repository for certain: `address_key`, with what ssh puts in (a server by its own
    name, the user, the port) and without the user of a web address (that says who asks, not for what)."""
    return len({address_key(re.sub(r'(?i)\A(https?://)[^/?#]*@', r'\1', by_its_server(url).url)) for url in (a, b)}) == 1


def address_for_others(given: str, used: str, ssh_first: bool = False) -> str:
    """The address of a repository as it goes into an invitation. `used` is what git uses here: the address as it was
    `given`, after the `url.<base>.insteadOf` rules of this machine. It can be of no use anywhere else: a rule may lead to a
    name from ~/.ssh/config (git@github-work:..., for a second GitHub account) or put a token in. Then it is `given`, if
    that is the same repository for certain; the invitation never names another one than the one that is used here. When
    both will do it is `given`, or with `ssh_first` the one that goes through ssh (for a private repository, where the
    other side was asked for an ssh key). GitHub is called by its own name. When none will do it is `used`: what is said
    about it is then about what git really uses."""
    good = []
    for url in (given, used) if one_repository(given, used) else (used,):
        if on_github(by_its_server(url).server) and not on_github(parse_host(url)):
            url = 'git@github.com:' + take_apart(url).path.lstrip('/')
        if works_elsewhere(url):                       # (what is looked at here, also for a token, is what will be printed)
            good.append(url)
    if ssh_first:
        good.sort(key=lambda u: not is_ssh_address(u))
    return good[0] if good else used


def address_notes(what: str, given: str, used: str, url: str) -> List[str]:
    """What is worth a second look about `url`, an address of `address_for_others`, before the invitation is sent."""
    notes = []
    if works_elsewhere(given) and not one_repository(given, used):
        notes.append('%s is %s: that is what git uses here, because a rule of git on this machine (`url.<base>.insteadOf`) '
                     'puts it in the place of %s. If the other side needs that one, change it before the invitation is sent'
                     % (what, shown(redact_url(url), 200), shown(redact_url(given), 200)))
    host = parse_host(url) or ''
    if SHORT_NAME_RE.match(host) and is_network_address(url):
        notes.append('%s calls the server `%s`: a name without a dot is usually one that only this machine (~/.ssh/config) '
                     'or this network knows. Unless the other side can use it as well, put the full name of the server '
                     'there before the invitation is sent' % (what, shown(host, 60)))
    return notes


class Invitation(NamedTuple):
    text: str                       # the invitation; what is not known is a <placeholder> in it
    left: List[str]                 # what the text still asks the sender to fill in
    notes: List[str]                # what is worth a second look before it goes to the other side
    lang: str                       # the language it is in


class NoInvitation(NamedTuple):
    why: str                        # why a new mailbox carries no invitation: the name of a text ('': it carries one)
    warnings: List[str]             # what `invite` would say about it, to be said by `create`


class InMailbox(NamedTuple):
    repo: str                       # the repository as GitHub names it: owner/name
    commit: str                     # the first commit of the mailbox, the one that carries INVITE.md


class Seen(NamedTuple):
    address: Tuple[str, str, str]   # the address of the mailbox as `mailbox_address` found it
    kit: Optional['KitCheckout']    # this copy of the kit as `kit_checkout` found it


GITHUB_SSH_RE = re.compile(r'\Agit@github\.com:([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})\Z')


def github_name(url: str) -> Optional[str]:
    """`owner/name` when `url` is the SSH address of a repository on GitHub, written the plain way
    (git@github.com:owner/name.git); None for every other address. It is the one kind of address that the invitation
    explains step by step, that reads the same to git and to a person (no `%`), and whose files have a page of their own."""
    m = GITHUB_SSH_RE.match(url)
    if not m:
        return None
    name = m.group(2)[:-4] if m.group(2).endswith('.git') else m.group(2)
    return None if name in ('', '.', '..') else '%s/%s' % (m.group(1), name)


# a name as servers on the internet have one: labels of letters, digits and hyphens, the last one starting with a letter
# (so no address in numbers, however it is spelled: 127.0.0.1, 0x7f.0.0.1, 127.1)
HOST_NAME_RE = re.compile(r'\A(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z')
LOCAL_ENDINGS = ('localhost', 'local', 'localdomain', 'internal', 'lan', 'home', 'corp')


def plain_address(url: str) -> bool:
    """Whether a stranger's git reads this address the way it is written, and it leads to a server that has a name of its
    own: no `%` (git would read another character there than the checks did), no address in numbers in any spelling,
    no name without a dot (`localhost`, a name from ~/.ssh/config), none that ends the way the names of somebody's own
    network do."""
    host = parse_host(url) or ''                            # (without the one dot that names the root; a second one stays)
    return (works_elsewhere(url) and '%' not in url and '[' not in url and bool(HOST_NAME_RE.match(host))
            and host.rsplit('.', 1)[-1].lower() not in LOCAL_ENDINGS)


def sentence_for(lang: str, where: InMailbox) -> str:
    """What the one who invites passes on. The link names the commit, so what it shows is the file as `create` wrote it:
    whoever can write to the mailbox can change the file later, and cannot change that."""
    return text(lang, 'tell_them', repo=where.repo,
                link='https://github.com/%s/blob/%s/%s' % (where.repo, where.commit, INVITE_NAME))


def first_commit_carries(repo: Repo, letter: str) -> bool:
    """Whether the commit holds the invitation exactly as it was checked: an ordinary file with these bytes. git decides
    what goes into a commit (an ignore rule of this machine, a filter, a hook), and the commit is what the other side reads."""
    listed = repo.run('ls-tree', 'HEAD', '--', INVITE_NAME, check=False)
    if listed.returncode != 0 or not listed.stdout.startswith('100644 blob '):
        return False
    try:
        return repo.show(INVITE_NAME, 'HEAD') == letter.encode('utf-8')
    except PigeonError:
        return False


def without_invitation(repo: Repo, clone: Path) -> None:
    """The first commit once more, without INVITE.md."""
    try:
        (clone / INVITE_NAME).unlink()
    except FileNotFoundError:
        pass
    repo.run('rm', '-q', '--cached', '--ignore-unmatch', '--', INVITE_NAME)
    repo.run('commit', '-q', '--amend', '--no-edit')


def only_what_was_written(repo: Repo, projects: List[str], carries: bool) -> None:
    """Refuses a new mailbox whose history is not what `create` made: one commit, on the branch that the first push sends
    and that HEAD is at; and at its top level something called INVITE.md only when it is the invitation that was checked
    (`carries`: a file) or a project of that name (a folder). The first push sends this history to the other side as it
    is and nobody looks at it first; a hook of this machine can add a commit or a file to it, or move the branch."""
    branch = 'refs/heads/' + repo.branch
    tip = repo.rev(branch + '^{commit}')
    count = repo.run('rev-list', '--count', branch, check=False).stdout.strip()
    listed = repo.run('ls-tree', '-z', branch, check=False, names=True)        # the top level: `<mode> <kind> <id>\t<name>`
    stray = []
    for entry in listed.stdout.split('\0'):
        about, _, name = entry.partition('\t')
        if name.lower() != INVITE_NAME.lower():
            continue
        kind = about.split(' ')[1:2]
        if not (kind == ['tree'] and name in projects) and not (kind == ['blob'] and carries and name == INVITE_NAME):
            stray.append(name)
    if tip is None or tip != repo.rev('HEAD^{commit}') or listed.returncode != 0 or count != '1' or stray:
        raise PigeonError('git on this machine %s by itself (a hook), so `pigeon create` cannot make a first commit that '
                          'holds only what it checked. Look at the hooks that git runs here (`git config --show-origin '
                          '--get-all core.hooksPath`), then run the command again.'
                          % ('puts a file called %s into the commits of this mailbox' % stray[0] if stray else
                             'adds commits to this mailbox'))


def linkable_on_github(repo: Repo, address: Tuple[str, str, str]) -> Optional[str]:
    """`owner/name` when this mailbox is one repository on GitHub that can be linked to: its address is the plain SSH
    one, and a push goes where a fetch comes from (a `pushurl` or a `pushInsteadOf` rule of this machine would send the
    first commit somewhere else than the link says)."""
    name = github_name(address[2])
    return name if name is not None and repo.push_urls() == [address[1]] else None


def invited_in_mailbox(peer: Peer, repo: Repo, address: Tuple[str, str, str]) -> Optional[Tuple[InMailbox, str]]:
    """Where the invitation of this mailbox is and which project it names, when `create` put it there on this machine
    and it can still be linked to: the commit is the one that `create` wrote down (never one that came from the remote),
    it is still the start of the history here, the project it names is still there, and the mailbox is still that one
    repository on GitHub."""
    try:
        commit, _, project = (peer.state_dir / INVITED_NAME).read_text(encoding='utf-8').strip().partition(' ')
    except (OSError, ValueError):
        return None
    if not re.match(r'\A(?:[0-9a-f]{40}|[0-9a-f]{64})\Z', commit) or not PROJECT_RE.match(project):
        return None
    name = linkable_on_github(repo, address)
    roots = repo.run('rev-list', '--max-parents=0', 'HEAD', check=False).stdout.split()
    if name is None or commit not in roots or not repo.exists_in(INVITE_NAME, commit):
        return None
    if project not in parse_tree(repo.ls_tree('HEAD')):        # (the invitation tells the other side to answer there)
        return None
    return InMailbox(name, commit), project


def invitation_for_the_mailbox(cfg: Config, peer: Peer, repo: Repo, lang: str,
                               projects: List[str]) -> Tuple[Optional[str], str, NoInvitation]:
    """The invitation as a new mailbox carries it (INVITE.md) with the name of the repository on GitHub, or why this
    mailbox will not carry one. The other side reads that file as it is, and nobody looks at it first: it is written only
    when nothing is left to fill in, when nothing about it deserves a second look, when both addresses in it are of the
    plain kind (the mailbox over SSH on GitHub, which is what the invitation explains and where the file can be linked
    to; the kit on a server with a name of its own), when the kit's commit is known to be on a branch of its `origin`, and
    when the text passes what a letter passes before it leaves (the secret formats, the deny lists). Otherwise, and
    whenever one of these cannot be found out, the invitation stays what it was: a text that `pigeon invite` prints for
    the sender."""
    def no(why: str, *said: str) -> Tuple[Optional[str], str, NoInvitation]:
        return None, '', NoInvitation(why, list(said))

    if any(p.lower() == INVITE_NAME.lower() for p in projects):     # (the folder of a project: no file of that name beside it)
        return no('no_invite_name')
    try:
        ck = kit_checkout()
        if ck is None:                                          # a copied folder: no address and no commit to name
            return no('no_invite_kit')
        seen = Seen(mailbox_address(repo, peer), ck)            # (what is checked below is what the text is made of)
        made = invitation(cfg, peer, repo, lang, project=projects[0], seen=seen)
        said = ['the invitation would still have <placeholders> for: %s (`pigeon invite` takes these options)'
                % '; '.join(made.left)] if made.left else []
        said += made.notes
        if said:
            return no('no_invite_warn', *said)
        name = github_name(seen.address[2])
        if name is None:
            return no('no_invite_address')
        if repo.push_urls() != [seen.address[1]]:               # (the link would name a repository that the push does not reach)
            return no('no_invite_elsewhere')
        if not plain_address(address_for_others(ck.given, ck.used)):
            return no('no_invite_kit_address')
        if ck.pushed is not True:                               # (not known is not yes)
            return no('no_invite_pushed')
        ensure_deny(cfg)
        said = ['the outbound checks refuse the invitation: ' + one_line(f.msg) for f in
                scan_bytes(INVITE_NAME, made.text.encode('utf-8'), load_deny(cfg.deny_paths(peer))) if f.kind != 'note']
    except (PigeonError, OSError, ValueError) as e:             # what could not be checked is not put there unseen
        # (ValueError: a template that is not UTF-8)
        return no('no_invite_warn', one_line(e))
    return no('no_invite_warn', *said) if said else (made.text, name, NoInvitation('', []))


def mailbox_address(repo: Repo, peer: Peer) -> Tuple[str, str, str]:
    """The address of this mailbox three times: as it was given to git, as git uses it here, and as it goes into an
    invitation (`address_for_others`). Refuses the one that cannot go there."""
    given, used = repo.given_url(), repo.remote_url()
    remote = address_for_others(given, used, ssh_first=True)
    if remote and url_may_hold_secret(remote):
        # the invitation is a text that is sent on, pasted into chats and mails: it must never carry a secret
        raise PigeonError('the address of this mailbox\'s remote (%s) contains a user name and password or a token, and '
                          'the invitation would pass it on to the other party. Change it to an address without '
                          'credentials first: git -C %s remote set-url origin <SSH address, or https address without '
                          'credentials>' % (redact_url(remote), for_shell(peer.clone)))
    odd = odd_character(remote)
    problem = ('it contains an invisible character (U+%04X at position %d)' % (ord(odd[1]), odd[0]) if odd else
               repo_url_problem(remote) if remote else None)
    if problem:
        raise PigeonError('the address of this mailbox\'s remote cannot go into an invitation: %s' % problem)
    return given, used, remote


def beside_the_invitation(cfg: Config, peer: Peer, repo: Repo, letter: str, made_in: Optional[str],
                          as_it_is: bool, seen: Seen) -> List[str]:
    """What `invite` says below the text, to the sender: what the checks of a letter have against it, and the sentence to
    send instead when the first commit of the mailbox carries this very invitation (`as_it_is`: no option asked for
    another one; then a mailbox with several projects is compared with the project that `create` named) and that text
    passes the same checks today. The text is printed by then, so nothing here fails the command, whatever goes wrong."""
    said: List[str] = []
    deny = None
    checked = False
    try:
        deny = load_deny(cfg.deny_paths(peer))
        said += ['warning: the outbound checks of a letter would refuse this text: ' + one_line(f.msg) for f in
                 scan_bytes(INVITE_NAME, letter.encode('utf-8'), deny) if f.kind != 'note']
        checked = True
    except Exception as e:                                      # noqa: BLE001 (see the last sentence above)
        said.append('warning: the outbound checks could not look at this text: ' + one_line(e))
    try:
        found = invited_in_mailbox(peer, repo, seen.address) if checked else None
        if found is not None:
            where, project = found
            carried = repo.show(INVITE_NAME, where.commit)
            same = carried == letter.encode('utf-8') or (as_it_is and carried == invitation(
                cfg, peer, repo, made_in, project=project, seen=seen).text.encode('utf-8'))
            if same and not any(f.kind != 'note' for f in scan_bytes(INVITE_NAME, carried, deny)):
                said.append(text(cfg.language, 'invite_sentence', project=project,
                                 sentence=sentence_for(made_in or cfg.language, where)))
            elif as_it_is and not same:
                said.append(text(cfg.language, 'invite_not_the_same'))
    except Exception:                                           # noqa: BLE001
        pass
    return said


def invitation(cfg: Config, peer: Peer, repo: Repo, made_in: Optional[str], lang: Optional[str] = None,
               kit_url: Optional[str] = None, kit_commit: Optional[str] = None, project: Optional[str] = None,
               seen: Optional[Seen] = None) -> Invitation:
    """The invitation to this mailbox, with what is known filled in. `made_in`: the language of the mailbox; `lang`,
    `kit_url`, `kit_commit` and `project` are what the sender asked for (checked by the caller); `seen`: the address of
    the mailbox and this copy of the kit as the caller looked at them, so that what it checks is what the text says."""
    given, used, remote = seen.address if seen is not None else mailbox_address(repo, peer)
    lang = lang or made_in or cfg.language
    left: List[str] = []                                  # what the text still asks the sender to fill in
    notes = address_notes('the address of the mailbox', given, used, remote)        # what is worth a second look first
    named_commit, kit_commit = kit_commit, (kit_commit.lower() if kit_commit else None)
    if project is None:                                   # the only one there is; with several the sender has to say
        try:
            projects = sorted(parse_tree(repo.ls_tree('HEAD')))
        except PigeonError:
            projects = []
        project = projects[0] if len(projects) == 1 else None
    ck = seen.kit if seen is not None else kit_checkout()     # this copy of the kit, when it is a clone of its own
    if ck is not None:
        ck_url = address_for_others(ck.given, ck.used)
        if kit_url is None and ck_url:
            if is_network_address(ck_url) and not kit_url_problem(ck_url):
                kit_url = ck_url
                notes += address_notes('the address of the kit', ck.given, ck.used, kit_url)
            else:
                notes.append('this copy of the kit was cloned from %s, which cannot go into the invitation as it is (a '
                             'local path, one with credentials in it, or one with characters that do not belong in an '
                             'address): pass --kit-url to `pigeon invite`' % shown(redact_url(ck_url), 80))
        if named_commit is None:
            kit_commit = ck.commit
            if ck.changes:
                notes.append('this copy of the kit differs from its commit (`pigeon verify` lists how): the other side '
                             'gets the commit, without those differences')
            if ck.pushed is False and kit_url and address_key(kit_url) == address_key(ck_url):     # (not of a mirror)
                notes.append('the kit commit %s is on no branch of `origin` that this copy knows of (as of the last fetch): '
                             'the other side cannot get it until it is pushed there' % ck.commit[:12])

    def filled(value: Optional[str], placeholder: str, what: str) -> str:
        if value:
            return value
        left.append(what)
        return placeholder

    tmpl = paper(lang, 'templates', 'INVITE.md')
    letter = render_template(
        tmpl.read_text(encoding='utf-8'), alias=peer.alias, me=peer.me, other=peer.other,
        # what the other side gets to read is in the language of the mailbox when `join` is not told another one
        lang='' if lang == (made_in or LANGS[0]) else ' --lang ' + lang,
        # the address stands in commands the other side pastes into a shell: quoted where it has to be (an ordinary
        # address needs no quotes and gets none)
        repo_url=filled(shlex.quote(remote) if remote else None, '<the repository URL: add the remote and push first>',
                        'the repository address'),
        kit_url=filled(shlex.quote(kit_url) if kit_url else None,
                       '<the git address of the kit: pass --kit-url, or run pigeon from a clone of the kit>',
                       'the git address of the kit (--kit-url)'),
        kit_commit=filled(kit_commit, '<the kit commit: pass --kit-commit, or run pigeon from a clone of the kit>',
                          'the kit commit (--kit-commit)'),
        project=filled(project, '<the first project: pass --project>', 'the first project (--project)'))
    return Invitation(letter, left, notes, lang)


def cmd_invite(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    peer = cfg.peer(a.alias)
    repo = repo_of(peer)
    address = mailbox_address(repo, peer)   # (what is wrong with the mailbox is said before what is wrong with an option)
    if a.project and not PROJECT_RE.match(a.project):
        raise PigeonError('bad --project %r (English letters, digits, . _ - only)' % a.project, code=2)
    problem = kit_url_problem(a.kit_url) if a.kit_url else None
    if problem:
        raise PigeonError('bad --kit-url: ' + problem, code=2)
    if a.kit_commit and not re.match(r'^(?:[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64})\Z', a.kit_commit):
        raise PigeonError('--kit-commit must be the full hash of a commit (40 hexadecimal digits: `git -C <the kit> '
                          'rev-parse HEAD`); a shortened hash is not accepted', code=2)
    made_in = mailbox_lang(manifest_of(peer.clone))
    seen = Seen(address, kit_checkout())                    # (one look at each, for the text and for what is said below it)
    letter, left, notes, lang = invitation(cfg, peer, repo, made_in, a.lang, a.kit_url, a.kit_commit, a.project, seen=seen)
    out(letter)
    if left:
        warn('warning: this invitation still has <placeholders> for: %s. Fill them in (or run the command again with the '
             'options) before it is sent.%s' % ('; '.join(left), ' Without the kit commit the other side cannot check '
                                                               'what they were given.' if any('commit' in x for x in left) else ''))
    for note in notes:
        warn('warning: ' + note)
    mine = cfg.language
    if not a.lang and lang != mine:
        warn(text(mine, 'invite_lang', its=text(mine, 'name_' + lang), own=text(mine, 'name_' + mine), alias=peer.alias,
                  code=mine))
    if not address[1]:
        warn('(the repository has no remote yet)')
    for line in beside_the_invitation(cfg, peer, repo, letter, made_in,
                                      as_it_is=not (a.lang or a.kit_url or a.kit_commit or a.project), seen=seen):
        warn(line)
    return 0


# ----------------------------------------------------------------------------------------------- mail reading

def note_unusable_folders(peer: Peer, repo: Repo, paths: List[str]) -> None:
    """Folders whose names pigeon cannot use are not skipped silently: whoever reads the output is told."""
    odd = unusable_folders(paths)
    if odd:
        warn('note: [%s] %d folder(s) have names pigeon cannot use (project names: English letters, digits, . _ - only), so the '
             'letters in them are not listed: %s. Ask the other side to rename them; to look at them yourself: '
             'git -C %s ls-tree -r --name-only %s'
             % (peer.alias, len(odd), ', '.join(shown(x, 40) for x in odd[:3]) + (', ...' if len(odd) > 3 else ''),
                for_shell(peer.clone), repo.ref))
    files = odd_letter_files(paths)
    if files:
        warn('note: [%s] %d file(s) in inbox/ or outbox/ folders are not named like letters (YYYYMMDD-HHMM_slug.md), so '
             'they are not listed as mail: %s. To look at them yourself: git -C %s ls-tree -r --name-only %s'
             % (peer.alias, len(files), ', '.join(shown(x, 50) for x in files[:3]) + (', ...' if len(files) > 3 else ''),
                for_shell(peer.clone), repo.ref))


def unreadable_reason(peer: Peer, proj: str, lid: str) -> Optional[str]:
    """Why a letter of the other side must not be read through the path in the clone (None: it is a plain file). A link
    there could lead to any file of this machine, and what an agent reads it may repeat in a letter."""
    f = letter_file(peer, proj, lid)
    try:
        check_plain_path(peer.clone, f)
    except PigeonError as e:
        return str(e)
    if not f.is_file():
        return 'the file is not in the clone (did the pull fail?): %s' % f
    return None


def print_unread(peer: Peer, repo: Repo, project: Optional[str], show_changed: bool = True,
                 must_exist: bool = False) -> int:
    paths = repo.ls_tree()
    if project:
        known = sorted(parse_tree(paths))
        if project not in known:
            msg = 'no project %r in mailbox %s (known: %s)' % (project, peer.alias, ', '.join(known) or 'none')
            if must_exist:
                raise PigeonError(msg)
    items = unread_letters(peer, paths, project)
    for proj, lid in items:
        why = unreadable_reason(peer, proj, lid)
        if why:                         # listed, so it is not lost, but no path to read it by is handed out
            out('SKIPPED %s/%s %s  (not read: %s)' % (peer.alias, proj, lid, shown(why, 300)))
            continue
        out('NEW %s/%s %s  %s' % (peer.alias, proj, lid, letter_file(peer, proj, lid)))
    if show_changed:
        for ln in steering_changes(peer, repo, paths):
            out('%s  [%s]' % (ln, peer.alias))
    note_unusable_folders(peer, repo, paths)
    return len(items)


def cmd_new(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    total = 0
    for peer, project in cfg.targets(a.target):
        repo = require_clone(peer)
        with repo.lock():
            repo.pull()
        total += print_unread(peer, repo, project, must_exist=True)
    if not total:
        out('no new mail')
    return 0


def cmd_wait(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    targets = cfg.targets(a.target)
    repos = [(p, proj, require_clone(p, background=True)) for p, proj in targets]
    for p, proj, repo in repos:
        if proj:
            try:
                known = sorted(parse_tree(repo.ls_tree()))
                if proj not in known:
                    warn('note: no project %r in mailbox %s yet (known: %s); waiting for the other side to start it. '
                         'If that was a typo, stop this and run it again.' % (proj, p.alias, ', '.join(known) or 'none'))
            except PigeonError:
                pass
    fails = 0
    gone: List[str] = []                # peers whose branch is not on the remote (deleted, or never pushed)
    unreadable: Dict[str, str] = {}     # peers whose mailbox was fetched but whose file list cannot be read: alias -> why
    poll = float(os.environ.get('PIGEON_POLL', a.poll))
    limit = max(1, int(30 * 60 / max(poll, 1)))
    reg = None
    try:                    # tell the sentinel somebody is waiting (and which agent session that is); never fatal
        from .sentinel_rules import Settings
        from .sentinel_store import register
        reg = register(cfg.home, 'waiters', Settings.from_config(cfg.sentinel).sessions_dir,
                       targets=[[p.alias, proj] for p, proj in targets])
    except PigeonError:
        pass
    old_term = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))     # so that the cleanup below runs
    try:
        while True:
            ok_any = False
            trees: Dict[str, List[str]] = {}           # what this round could read: alias -> every path of the mailbox
            for peer, project, repo in repos:
                if not repo.fetch():
                    continue
                if repo.rev(repo.ref) is None:      # fetched, and the branch is not there: no letter can ever arrive
                    if peer.alias not in gone:
                        gone.append(peer.alias)
                        warn('note: [%s] the remote has no branch %s (it was deleted, or nothing was ever pushed to it): '
                             'nothing can arrive until it is back' % (peer.alias, peer.branch))
                    continue
                if peer.alias in gone:
                    gone.remove(peer.alias)
                try:
                    trees[peer.alias] = repo.ls_tree()
                except PigeonError as ex:
                    # what cannot be read is not "nothing new": said (once for each reason), and not counted as a round
                    # that worked, so that a wait on nothing but unreadable mailboxes ends instead of going on in silence
                    if unreadable.get(peer.alias) != str(ex):
                        unreadable[peer.alias] = str(ex)
                        warn('note: [%s] the mailbox cannot be read (%s): no letter can be noticed until that is solved'
                             % (peer.alias, shown(str(ex), 200)))
                    continue
                unreadable.pop(peer.alias, None)
                ok_any = True
            fails = 0 if ok_any else fails + 1
            if fails >= limit:
                if unreadable:
                    raise PigeonError('stopping the wait: the mailbox of %s cannot be read, so no letter can be noticed '
                                      '(%s)' % (', '.join(sorted(unreadable)), shown(sorted(unreadable.values())[0], 200)))
                raise PigeonError('GitHub (the remote) has been unreachable for 30 minutes; stopping the wait%s'
                                  % (' (the branch of %s is not on the remote)' % ', '.join(gone) if gone else ''))
            found = 0
            for peer, project, repo in repos:
                paths = trees.get(peer.alias)
                if paths is None:
                    if peer.alias in unreadable or peer.alias in gone:
                        continue
                    try:
                        paths = repo.ls_tree()          # the fetch failed: what the last one that worked brought
                    except PigeonError:
                        continue
                n = len(unread_letters(peer, paths, project))
                if n:
                    with repo.lock():
                        repo.pull()          # so the letter files exist in the clone when the caller reads them
                    found += print_unread(peer, repo, project)
            if found:
                return 0
            if reg:
                reg.touch()
            time.sleep(poll)
    finally:
        signal.signal(signal.SIGTERM, old_term)
        if reg:
            reg.remove()


def locate_letter(peer: Peer, tree: Dict[str, Dict[str, List[str]]], raw: str,
                  project: Optional[str]) -> Tuple[str, str]:
    """(project, letter id) of the letter of the other side that a person named: an id, `<project>/<id>`, or the path
    that `pigeon new` printed. A name that fits no letter, or letters of several projects, is an error: two projects
    can hold letters with the same id, and marking the wrong one as read would hide a letter nobody has read."""
    proj, lid = split_id(raw)
    if project and proj and project != proj:
        raise PigeonError('--project %s contradicts %s: name one project' % (shown(project, 40), shown(raw, 80)))
    proj = project or proj
    where = [p for p in sorted(tree) if lid in tree[p][peer.incoming]]
    if proj:
        if lid not in tree.get(proj, {}).get(peer.incoming, []):
            raise PigeonError('%s is not a letter from %s in project %s of mailbox %s (if it arrived just now, run '
                              '`pigeon new` first)' % (lid, peer.other, shown(proj, 40), peer.alias))
        return proj, lid
    if not where:
        raise PigeonError('there is no letter %s from %s in mailbox %s (if it arrived just now, run `pigeon new` '
                          'first)' % (lid, peer.other, peer.alias))
    if len(where) > 1:
        raise PigeonError('%s exists in several projects of mailbox %s (%s): name the one you mean, e.g. '
                          '`pigeon seen %s/%s`' % (lid, peer.alias, ', '.join(shown(w, 40) for w in where), where[0], lid))
    return where[0], lid


def cmd_seen(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    if a.all:
        total = 0
        targets = cfg.targets(a.peer) if a.peer else cfg.targets(None)
        for peer, _ in targets:
            repo = require_clone(peer)
            items = unread_letters(peer, repo.ls_tree(), a.project)
            total += len(mark_seen(peer, items, every_clone(cfg, peer)))
        out('marked %d letter(s) as seen' % total)
        return 0
    if not a.ids:
        raise PigeonError('give one or more letter ids, or use --all [--peer <alias>] [--project <name>]')
    if a.peer:
        peer = cfg.peer(a.peer)
    elif len(cfg.peers) == 1:
        peer = next(iter(cfg.peers.values()))
    else:
        # several peers: the letter must be unread in exactly one of them
        proj0, lid0 = split_id(a.ids[0])
        if a.project and proj0 and a.project != proj0:
            raise PigeonError('--project %s contradicts %s: name one project' % (shown(a.project, 40), shown(a.ids[0], 80)))
        proj0 = a.project or proj0
        owners = [p for p in cfg.peers.values()
                  if any(lid == lid0 and (not proj0 or proj == proj0) for proj, lid in unread_letters(p, repo_of(p).ls_tree()))]
        if len(owners) != 1:
            raise PigeonError('cannot tell which mailbox %s belongs to: add --peer <alias>' % lid0)
        peer = owners[0]
    tree = parse_tree(require_clone(peer).ls_tree())
    items = [locate_letter(peer, tree, raw, a.project) for raw in a.ids]       # every name is checked before any is marked
    for proj, lid in mark_seen(peer, items, every_clone(cfg, peer)):
        out('seen %s/%s' % (proj, lid))
    return 0


def cmd_projects(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    for peer in cfg.peer_targets(a.target):
        repo = require_clone(peer)
        paths = repo.ls_tree()
        tree = parse_tree(paths)
        seen = read_id_set(peer.seen_path)
        out('%s (me=%s, other=%s)' % (peer.alias, peer.me, peer.other))
        for proj in sorted(tree):
            inc = tree[proj][peer.incoming]
            out('  %-30s from them: %d (%d unread)   from me: %d'
                % (shown(proj, 30), len(inc), len([i for i in inc if not is_seen(seen, proj, i)]),
                   len(tree[proj][peer.outgoing])))
        note_unusable_folders(peer, repo, paths)
    return 0


# --------------------------------------------------------------------------------------------------- sending

def cmd_send(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    peer, project = cfg.one_target(a.project, a.peer)
    if a.allow_clone_path:
        need_unscoped(cfg, 'carries files from one collaboration to another, which only a person decides')
    if not project:
        raise PigeonError('name the project: pigeon send [<peer>/]<project> <slug> <re-id or -> </abs/body.md> [files]')
    re_id = None if a.re in ('-', '') else a.re
    allow_internal = a.allow_internal or os.environ.get('PIGEON_ALLOW_INTERNAL') == '1'
    lid, path = send_letter(cfg, peer, project, a.slug, re_id, a.body, a.attachments, new_project=a.new_project,
                            auto=a.auto, allow_no_summary=a.allow_no_summary, allow_internal=allow_internal,
                            allow_clone_path=a.allow_clone_path)
    out('sent %s' % lid)
    return 0


def cmd_scan(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    if not ALIAS_RE.match(a.alias):                # (a path where the mailbox belongs: no file is checked against a guess)
        raise PigeonError('the first argument is the mailbox whose deny list applies, the files come after it: '
                          'pigeon scan <alias> </absolute/path/file>...')
    if not a.files:
        raise PigeonError('no file was named: pigeon scan <alias> </absolute/path/file>...', code=2)
    peer = cfg.one_peer(a.alias)
    results = scan_files(cfg, peer, a.files)
    out('the outbound checks of mailbox %s (nothing is sent):' % one_line(peer.alias))
    blocked = 0
    for r in results:
        stopped = any(x.kind != 'note' for x in r.findings)
        blocked += stopped
        if stopped:
            out('blocked  %s' % one_line(r.path))
        else:
            out('ok       sha256 %s  %s  %s' % (r.sha256, human_size(r.size), one_line(r.path)))
        for x in r.findings:
            out('         %s%s' % ('note: ' if x.kind == 'note' else '', one_line(x.msg)))
    if blocked:
        raise PigeonError('blocked by the outbound checks: %d of %d file(s). Do not send a blocked file, in a letter or '
                          'any other way: correct it and scan it again. When the deny list is the only reason that file '
                          'was blocked, the human decides, after looking at exactly that file.' % (blocked, len(results)))
    return 0


def cmd_push(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    allow_internal = a.allow_internal or os.environ.get('PIGEON_ALLOW_INTERNAL') == '1'
    for peer in cfg.peer_targets(a.target):
        n = push_pending(cfg, peer, allow_internal)
        out('%s: %s' % (peer.alias, 'pushed %d commit(s)' % n if n else 'nothing to push'))
    return 0


# ------------------------------------------------------------------------------------------ steering review

def cmd_review_diff(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    code = 0
    for peer in cfg.peer_targets(a.target):
        repo = require_clone(peer)
        changed, diff, head = review_diff(peer, repo)
        if repo.last_fetch_problem:
            # the review of an old copy is not the review of what the other side has now: said, and not an exit 0
            warn('warning: [%s] git fetch failed, so what follows is the state of the last fetch that worked, not what '
                 'the other side has now.%s' % (peer.alias, fetch_problem_note(repo)))
            code = 3
        out('== %s: %s' % (peer.alias, 'no differences from the reviewed baseline' if not changed else 'differs from '
                                                                                                  'the baseline'))
        for ln in changed:
            out(visible(ln))
        if diff:
            out(visible(diff))                 # a file of the other side cannot move the cursor or clear the screen
        if changed and head:
            out('(this is commit %s. When a person has read all of it: `pigeon accept %s --commit %s` records exactly '
                'this state as reviewed)' % (head[:12], peer.alias, head))
    return code


def cmd_accept(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    peer = cfg.one_peer(a.target)
    repo = require_clone(peer)
    head, n = accept_baseline(peer, repo, commit=a.commit, clones=every_clone(cfg, peer))
    out('baseline for %s = %s, %d steering file(s)' % (peer.alias, head, n))
    if not a.commit:
        out('(nothing was fetched: that is origin/%s as the last `pigeon new` or `pigeon review-diff` left it. To record '
            'exactly the commit a person read, name it: `pigeon accept %s --commit <sha>`)' % (peer.branch, peer.alias))
    return 0


# ------------------------------------------------------------------------------------------------- config

def cmd_config(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    if a.config_cmd == 'set':
        need_unscoped(cfg)
    if a.config_cmd == 'path':
        out(str(cfg.path))
        return 0
    if a.config_cmd == 'show' or not a.config_cmd:
        out(json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if a.config_cmd == 'set':
        try:
            val = json.loads(a.value)
        except ValueError:
            val = a.value
        key = a.key
        if key == 'lang':
            if val not in LANGS:
                raise PigeonError('lang must be one of %s' % ', '.join(LANGS))
            cfg.lang = val
        elif key == 'default_peer':
            if val and val not in cfg.peers:
                raise PigeonError('unknown peer %r' % val)
            cfg.default_peer = val or None
        elif key.split('.')[0] in ('notify', 'sentinel'):
            top, _, rest = key.partition('.')
            target = getattr(cfg, top)
            if not rest:
                if not isinstance(val, dict):
                    raise PigeonError('%s must be a JSON object' % top)
                setattr(cfg, top, val)
            else:
                node = target
                parts = rest.split('.')
                for p in parts[:-1]:
                    node = node.setdefault(p, {})
                node[parts[-1]] = val
            if top == 'sentinel':
                from .sentinel_rules import Settings
                Settings.from_config(cfg.sentinel)          # refuse what the sentinel could not start with
            elif cfg.notify:
                from . import notify as notifymod
                if not notifymod.configured(cfg.notify):
                    raise PigeonError('notify needs "command": [...] or "webhook": {...}; set that first (see '
                                      'PLAYBOOK.md, section 7)')
        else:
            raise PigeonError('settable keys: lang, default_peer, notify[.x], sentinel[.x]; a mailbox is changed with '
                             '`pigeon peers set` (deny list, notification channel, trailer) or `pigeon peers add --force`')
        cfg.save()
        out(text(cfg.language, 'lang_set', docs=paper(cfg.language, 'README.md')) if key == 'lang' else 'ok')
        return 0
    raise PigeonError('unknown config command')


# --------------------------------------------------------------------------------------------- verify / doctor

class KitCheckout(NamedTuple):
    """The kit's own git checkout: which commit it is at, where it came from, and whether its files are that commit."""
    commit: str                     # the full hash of HEAD
    given: str                      # the address of `origin` as it was given to git ('' when there is none) ...
    used: str                       # ... and what the rules of git on this machine make of it; see address_for_others
    changes: List[str]              # what is not exactly the commit (empty: every file is the commit); see `kit_changes`
    pushed: Optional[bool]          # whether the commit is on a branch of `origin`, as last fetched (None: could not tell)


NOT_A_CHECKOUT = ('this copy of the kit is not a git checkout of its own (a development copy, or one that was copied '
                  'without its .git folder): there is nothing to compare it with')
KIT_GIT_ENV_DROP = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR')


def _kit_git(*args: str, index: str = '') -> Optional[str]:
    """What `git <args>` prints in the kit directory, or None when it fails. The variables that point git somewhere
    else are not passed on: the answer is about THIS folder. `index` is the index file to use instead of the kit's own."""
    env = {k: v for k, v in os.environ.items() if k not in KIT_GIT_ENV_DROP}
    env['GIT_TERMINAL_PROMPT'] = '0'
    if index:
        env['GIT_INDEX_FILE'] = index
    try:
        r = subprocess.run(['git', '-C', str(KIT_DIR), '-c', 'core.quotepath=false'] + list(args), capture_output=True,
                           timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.as_text(r.stdout, exact=True) if r.returncode == 0 else None


def kit_changes(commit: str) -> List[str]:
    """How the files in the kit directory differ from `commit` (the one it is at), one line of words per difference: a file
    that was changed, one that is missing, a link where there was a file, a file the kit does not have (compiled Python
    and other leftovers that .gitignore hides included: nothing but the commit is part of the kit). git compares the
    files with an index made from the commit there and then: the kit's own index can say that a file need not be looked
    at. (The commit is named, not `HEAD`: somebody can check out another one while this runs, and then the answer is not
    about the commit that is printed.)"""
    with tempfile.TemporaryDirectory(prefix='pigeon-kit-') as d:
        index = os.path.join(d, 'index')
        status = (_kit_git('status', '--porcelain=v1', '-z', '--ignored', '--untracked-files=all', index=index)
                  if _kit_git('read-tree', commit, index=index) is not None else None)
    if status is None:
        return ['git could not say what differs from the commit: run `git -C %s status`' % for_shell(KIT_DIR)]
    found: List[str] = []
    for entry in status.split('\0'):
        if len(entry) < 4:
            continue
        xy, path = entry[:2], shown(entry[3:], 120)
        if xy == '??':
            found.append('not part of the kit: %s' % path)
        elif xy == '!!':
            found.append('not part of the kit (git ignores it: compiled Python, or a leftover): %s' % path)
        elif 'D' in xy:
            found.append('missing: %s' % path)
        elif 'T' in xy:
            found.append('a link where the kit has a file, or a file where it has a link: %s' % path)
        else:
            found.append('modified: %s' % path)
    return found


def kit_checkout() -> Optional[KitCheckout]:
    """The git checkout this kit runs from; None when it is not one of its own (the top of the work tree must be the kit
    directory itself: a development copy lives inside the development repository, and its commit is no use to anybody)."""
    top = _kit_git('rev-parse', '--show-toplevel')
    if top is None or os.path.realpath(top.strip()) != os.path.realpath(str(KIT_DIR)):
        return None
    commit = (_kit_git('rev-parse', '--verify', '-q', 'HEAD') or '').strip()
    if not commit:
        return None
    given = (_kit_git('config', '-z', '--get-all', 'remote.origin.url') or '').split('\0', 1)[0]
    used = (_kit_git('remote', 'get-url', 'origin') or '\n')[:-1]               # (only the line end that git adds)
    on = _kit_git('for-each-ref', '--contains', commit, '--format=%(refname)', 'refs/remotes/origin')
    return KitCheckout(commit, given, used, kit_changes(commit), None if on is None else bool(on.strip()))


def verify_kit() -> List[str]:
    """Problems with this copy of the kit: what differs from the commit it is at (empty list: it is exactly that commit)."""
    ck = kit_checkout()
    return [NOT_A_CHECKOUT] if ck is None else ck.changes


def cmd_verify(a: argparse.Namespace) -> int:
    ck = kit_checkout()
    if ck is None:
        out('FAIL ' + NOT_A_CHECKOUT)
        return 1
    if ck.changes:
        for p in ck.changes:
            out('FAIL ' + p)
        out('This copy of the kit is not exactly the commit it is at. Do not use it until you know why '
            '(`git -C %s status`); to start over, clone it again.' % for_shell(KIT_DIR))
        return 1
    out('ok: every file is exactly commit %s (kit %s)' % (ck.commit, __version__))
    if (_kit_git('config', '--type=bool', '--get', 'core.filemode') or '').strip() == 'false':
        out('(what is in the files, that is: this clone does not track which files are executable, core.filemode is false)')
    return 0


def loose_permissions(home: Path) -> List[str]:
    """Files and directories under the pigeon home that other users could read (nothing there should be)."""
    loose = []
    for root, dirs, files in os.walk(str(home)):
        for name in ['.'] + dirs + files:
            p = os.path.join(root, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o077:
                loose.append(p)
    return loose


def cmd_doctor(a: argparse.Namespace) -> int:
    cfg = cfg_of(a)
    if a.alias:
        cfg.peer(a.alias)                       # a mistyped name is an error, not an empty report
    bad = warned = 0

    def line(level: str, msg: str) -> None:
        """ok | info (optional) | warn (worth a look) | FAIL (fix it)"""
        nonlocal bad, warned
        if level == 'FAIL':
            bad += 1
        elif level == 'warn':
            warned += 1
        out('%-4s %s' % (level, msg))

    py = sys.version_info
    line('ok' if py >= (3, 8) else 'FAIL', 'python %d.%d.%d' % py[:3] + ('' if py >= (3, 8) else ' (3.8 or newer needed)'))
    g = shutil.which('git')
    line('ok' if g else 'FAIL', 'git: %s' % (g or 'not found'))
    ck = kit_checkout()
    if ck is None:
        line('warn', 'kit integrity: ' + NOT_A_CHECKOUT)
    elif ck.changes:
        line('FAIL', 'kit integrity: %d difference(s) from commit %s (run `pigeon verify`)' % (len(ck.changes), ck.commit[:12]))
    else:
        line('ok', 'kit integrity: the files are commit %s (kit %s)' % (ck.commit[:12], __version__))
    line('ok' if cfg.path.exists() else 'warn', 'config: %s' % cfg.path)
    line('ok', 'language: %s%s (your notifications, what to do next, the mailboxes you create; `pigeon config set lang %s` changes '
               'it)' % (cfg.language, '' if cfg.lang else ', the default', '|'.join(x for x in LANGS if x != cfg.language)))
    if not cfg.peers:
        line('warn', 'no mailbox yet: run `pigeon join <repo-url> --git-email <noreply address>` (you were invited) or '
                     '`pigeon create <alias> --other <GitHub account> --git-email <noreply address>` (you invite someone)')
    if cfg.home.exists():
        loose = loose_permissions(cfg.home)
        line('warn' if loose else 'ok', 'permissions: %s' % (
            '%d file(s)/folder(s) under %s can be read by other users: run `chmod -R go-rwx %s`'
            % (len(loose), cfg.home, for_shell(cfg.home)) if loose else 'everything under %s is private to you' % cfg.home))
    deny = cfg.deny_path()
    # with a mailbox configured the missing list is a problem (`pigeon send` refuses), before that it is only a heads-up
    line('ok' if deny.exists() else ('FAIL' if cfg.peers else 'warn'),
         'deny list: %s%s' % (deny, '' if deny.exists() else ' (missing: `pigeon send` refuses until it exists)'))
    readers = pdf_readers()
    line('ok' if readers else 'info', 'text in PDF attachments: %s' % (
        'read with %s' % readers[0][0] if readers else 'not checked before it is sent (optional: install `pdftotext`, a part '
                                                      'of poppler, or `gs`, Ghostscript)'))
    for alias, peer in sorted(cfg.peers.items()):
        if a.alias and a.alias != alias:
            continue
        repo = repo_of(peer)
        if not repo.is_repo():
            line('FAIL', '[%s] %s is not a git clone' % (alias, peer.clone))
            continue
        line('ok', '[%s] clone %s, me=%s other=%s role=%s' % (alias, peer.clone, peer.me, peer.other, peer.role))
        for label, where in (('state folder', peer.state_dir), ('seen file', peer.seen_path),
                             ('baseline folder', peer.baseline_path)):         # where they are, named or not
            why = state_path_problem(cfg, peer.clone, where)
            if why:
                line('FAIL', '[%s] the %s: %s' % (alias, label, why))
        raw_url = repo.remote_url()
        url = redact_url(raw_url)               # this report is pasted into messages: no secret may be in it
        # the branch by its full name, and the answer read line by line: a pattern in `ls-remote` matches the END of a
        # ref name, so a tag called like the branch (or a branch `x/main`) would be taken for it
        r = repo.run('ls-remote', '--exit-code', '-q', 'origin', repo.head_ref, check=False, timeout=30)
        listed = {ln.split('\t', 1)[1].strip() for ln in r.stdout.splitlines() if '\t' in ln}
        if r.returncode == 0 and repo.head_ref in listed:
            line('ok', '[%s] remote %s reachable' % (alias, url or '(none)'))
        elif r.returncode in (0, 2):                  # answered, and the branch is not among the refs
            line('FAIL', '[%s] remote %s is reachable, but it has no branch %s (deleted, or nothing was ever pushed to it)'
                 % (alias, url or '(none)', peer.branch))
        else:
            line('FAIL', '[%s] remote %s NOT reachable without a password prompt: %s' % (
                alias, url or '(none)', repo.said(r)[:120] or 'ls-remote failed'))
        why = push_address_problem(repo)
        if why:
            line('FAIL', '[%s] %s' % (alias, why))
        if raw_url and url_may_hold_secret(raw_url):
            line('warn', '[%s] the remote address holds a user name and password or a token (it is in .git/config in '
                         'plain text, and `pigeon invite` refuses it): use an SSH address, or https without credentials '
                         'and a credential helper: `git -C %s remote set-url origin <address>`' % (alias, for_shell(peer.clone)))
        if peer.deny:
            line('ok' if peer.deny.is_file() else 'FAIL', '[%s] deny list for this mailbox only: %s%s' % (
                alias, peer.deny, '' if peer.deny.is_file() else ' (missing: `pigeon send` refuses until it exists; '
                                                                 '`pigeon peers set %s --no-deny` removes it)' % alias))
        prob = noreply_problem(peer, repo)
        ident = repo.identity()                  # what git will really put on the next commit (git var), not just user.email
        who = (ident['author'] if ident['author'] == ident['committer']
               else 'author %s / committer %s' % (ident['author'] or '(none)', ident['committer'] or '(none)'))
        env_set = any(os.environ.get(v) for v in ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL'))
        line('FAIL' if prob else 'ok', '[%s] commit identity %s%s%s' % (
            alias, who or '(none)', ' -- not a GitHub noreply address' if prob else '',
            ' (GIT_AUTHOR_EMAIL / GIT_COMMITTER_EMAIL is set in this shell and wins over the clone\'s user.email)'
            if env_set else ''))
        sym = repo.config_get('core.symlinks').lower()
        line('ok' if sym == 'false' else 'warn', '[%s] symbolic links from the other side %s' % (
            alias, 'are checked out as plain files (core.symlinks=false)' if sym == 'false' else
            'would be checked out as links: `git -C %s config core.symlinks false`' % for_shell(peer.clone)))
        line('ok' if repo.current_branch() == peer.branch else 'FAIL',
             '[%s] branch %s' % (alias, repo.current_branch() or '(detached)'))
        line('ok' if (peer.baseline_path / 'reviewed.sha256').exists() else 'warn',
             '[%s] reviewed baseline %s' % (alias, 'recorded' if (peer.baseline_path / 'reviewed.sha256').exists()
                                            else 'missing: run `pigeon review-diff`, then `pigeon accept`'))
        try:
            ch = steering_changes(peer, repo)
        except PigeonError as ex:                # what cannot be looked at is not "the same as the baseline"
            line('warn' if repo.rev(repo.ref) is None else 'FAIL', '[%s] steering files could not be checked: %s' % (
                alias, shown(str(ex), 200) + (' (nothing was fetched yet: run `pigeon new`)'
                                              if repo.rev(repo.ref) is None else '')))
        else:
            line('warn' if ch else 'ok', '[%s] steering files %s' % (
                alias, 'differ from the reviewed baseline: %s (read them with `pigeon review-diff %s`; only a person '
                       'runs `pigeon accept`)' % ('; '.join(c[8:] if c.startswith('CHANGED ') else c for c in ch[:3]), alias)
                if ch else 'match the reviewed baseline'))
        ahead = repo.ahead_of_origin()
        if ahead is None:
            line('warn', '[%s] cannot tell what is waiting to be pushed: there is no %s in this clone (run `pigeon new`, '
                         'or `git -C %s fetch`)' % (alias, repo.ref, for_shell(peer.clone)))
        elif ahead:
            held = unpushed_problem(cfg, peer, repo)
            line('FAIL' if held else 'warn', '[%s] %d commit(s) not pushed%s' % (
                alias, ahead, ': some of them are not letters or attachments that pigeon sent, so `pigeon send` and '
                              '`pigeon push` refuse (details: `pigeon push %s`)' % alias if held else ': `pigeon push`'))
        else:
            line('ok', '[%s] nothing waiting to be pushed' % alias)
    if cfg.peers:
        from . import notify as notifymod
        from .sentinel_rules import Settings
        from .sentinel_store import evaluator_state
        try:
            S = Settings.from_config(cfg.sentinel)
        except PigeonError as e:
            line('FAIL', 'sentinel settings: %s' % e)
        else:
            table = proc.snapshot()
            line('ok' if table else 'warn', 'process table (`ps`): %s' % (
                'available' if table else 'not available: the sentinel cannot see running `pigeon wait` processes'))
            es = evaluator_state(cfg.home, S, table, time.time())
            line('ok' if es['fresh'] else 'info', 'sentinel: %s' % (
                'running (pid %s)' % es['pid'] if es['fresh'] else 'not running (optional: `pigeon sentinel ensure`; '
                                                                    'PLAYBOOK.md, section 6)'))
            if notifymod.configured(cfg.notify) or all(notifymod.configured(p.notify) for p in cfg.peers.values()):
                line('ok', 'notifications: %s' % notifymod.describe(cfg.notify))
            else:
                line('info', 'notifications: none configured (optional: without one the sentinel can record events '
                             'but cannot reach you; see `pigeon sentinel test-notify`)')
    if len(cfg.peers) > 1 and not cfg.scope and not a.alias:
        out('note: this report lists every mailbox on this machine. When you paste it into a message, run '
            '`pigeon doctor <alias>` for the one mailbox the message is about: the others are nobody else\'s business.')
    if bad:
        out('%d problem(s) to fix' % bad)
    elif warned:
        out('nothing is broken, but %d warning(s) above deserve a look (info lines are optional)' % warned)
    else:
        out('everything needed is in place')
    return 1 if bad else 0


# ------------------------------------------------------------------------------------------------------ demo

def cmd_demo(a: argparse.Namespace) -> int:
    """A local playground with a bare repository standing in for GitHub and two people, in a temporary directory. They speak the
    language of whoever runs it."""
    try:
        lang = cfg_of(a).language
    except PigeonError:                      # settings that cannot be read: this shows how it works all the same
        lang = LANGS[0]
    root = Path(tempfile.mkdtemp(prefix='pigeon-demo-'))
    try:
        bare = root / 'remote.git'
        env_base = dict(os.environ, GIT_TERMINAL_PROMPT='0')
        for var in ('PIGEON_SCOPE', 'PIGEON_ALLOW_INTERNAL', 'PIGEON_POLL'):
            env_base.pop(var, None)          # the demo is two unscoped people with the checks on: nothing of the caller's
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(bare)], check=True)
        launcher = str(KIT_DIR / 'bin' / 'pigeon')

        def run(who: str, *args: str) -> str:
            env = dict(env_base, PIGEON_HOME=str(root / who / 'home'), HOME=str(root / who))
            r = subprocess.run([sys.executable, launcher] + list(args), capture_output=True, text=True, env=env)
            shown = '[%s] pigeon %s' % (who, ' '.join(args))
            out(shown)
            for ln in (r.stdout + r.stderr).strip().splitlines():
                out('    ' + ln)
            if r.returncode not in (0,):
                raise PigeonError('demo step failed: %s' % shown)
            return r.stdout

        (root / 'alice').mkdir()
        (root / 'bob').mkdir()
        if lang != LANGS[0]:
            run('alice', 'config', 'set', 'lang', lang)                  # (bob's is that of his first mailbox)
        run('alice', 'create', 'demo', '--me', 'alice', '--other', 'bob', '--dir', str(root / 'alice' / 'box'),
            '--project', 'hello', '--remote', str(bare), '--git-email', 'alice@example.invalid', '--id-offset', '+00:00')
        subprocess.run(['git', '-C', str(root / 'alice' / 'box'), 'push', '-q', '-u', 'origin', 'main'], check=True)
        run('bob', 'join', str(bare), '--alias', 'demo', '--me', 'bob', '--dir', str(root / 'bob' / 'box'),
            '--git-email', 'bob@example.invalid')
        (root / 'alice' / 'letter.md').write_text(text(lang, 'demo_letter'), encoding='utf-8')
        run('alice', 'send', 'demo/hello', 'welcome', '-', str(root / 'alice' / 'letter.md'))
        new = run('bob', 'new')
        m = re.search(r'NEW demo/hello (\S+)', new)
        if m:
            run('bob', 'seen', m.group(1))
            (root / 'bob' / 'reply.md').write_text(text(lang, 'demo_answer'), encoding='utf-8')
            run('bob', 'send', 'demo/hello', 're-welcome', m.group(1), str(root / 'bob' / 'reply.md'))
        run('alice', 'new')
        out(text(lang, 'demo_end', repo=bare))
        return 0
    finally:
        if a.keep:
            out('kept: %s' % root)
        else:
            shutil.rmtree(str(root), ignore_errors=True)


# ------------------------------------------------------------------------------------------------ the parser

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog='pigeon', description='Mailbox kit for collaborating through a private git repo.')
    p.add_argument('--home', help='config directory (default: $PIGEON_HOME or ~/.config/pigeon)')
    p.add_argument('--scope', help='work with these mailboxes only (comma-separated aliases; default: $PIGEON_SCOPE)')
    p.add_argument('--version', action='version', version='pigeon-kit %s' % __version__)
    sp = p.add_subparsers(dest='cmd')

    j = sp.add_parser('join', help='join a mailbox you were invited to (clone + configure)')
    j.add_argument('repo', help='repository URL (or path) from your invitation')
    j.add_argument('--me', help='the name you sign your letters with (default: your GitHub account, from the noreply address '
                                'in --git-email)')
    j.add_argument('--alias', help='local name of this mailbox (default: from the repository name)')
    j.add_argument('--dir', help='where to clone (default: the folder pigeon/<alias> next to the kit)')
    j.add_argument('--role', choices=('owner', 'guest'), help='only when the repository has no mailbox.json that names the '
                                                              'two parties: which of them you are')
    j.add_argument('--other', help='only together with --role: the name the other side signs with')
    j.add_argument('--branch', help='branch of the mailbox (default: the default branch of the repository)')
    j.add_argument('--id-offset', help='UTC offset of letter ids, e.g. +08:00 (default: from mailbox.json)')
    j.add_argument('--git-name', help='commit author name (default: your git configuration)')
    j.add_argument('--git-email', help='commit email (a GitHub noreply address when the remote is GitHub)')
    j.add_argument('--require-noreply', choices=('auto', 'yes', 'no'),
                   help='check for a GitHub noreply commit email (auto: only when the remote is github.com)')
    j.add_argument('--trailer', help='git trailer line added to commits made by pigeon')
    j.add_argument('--lang', choices=LANGS, help='the language pigeon speaks with you, when you have not set one yet (default: that '
                                                 'of this mailbox); `pigeon config set lang` changes it at any time')
    j.add_argument('--accept-steering', action='store_true',
                   help='accept files that can steer an agent session, after a person has read them (see the output)')
    j.add_argument('--force', action='store_true', help='replace an existing mailbox of the same alias')
    j.set_defaults(fn=cmd_join)

    c = sp.add_parser('create', help='start a new mailbox for a collaborator (you become the owner)')
    c.add_argument('alias')
    c.add_argument('--other', required=True, help='the GitHub account of the person you invite: the name their letters are '
                                                  'signed with (or another short name for them)')
    c.add_argument('--me', help='the name you sign your letters with (default: your GitHub account, from the noreply address '
                                'in --git-email)')
    c.add_argument('--dir', help='where to create the clone (default: the folder pigeon/<alias> next to the kit)')
    c.add_argument('--project', action='append', help='first project folder(s); repeatable')
    c.add_argument('--remote', help='git remote URL to set (you still create the empty repository yourself)')
    c.add_argument('--branch', help='branch of the mailbox (default: main)')
    c.add_argument('--id-offset', help='UTC offset of letter ids (default: this machine)')
    c.add_argument('--git-name', help='commit author name (default: your git configuration)')
    c.add_argument('--git-email', help='commit email (a GitHub noreply address when the remote is GitHub)')
    c.add_argument('--require-noreply', choices=('auto', 'yes', 'no'),
                   help='check for a GitHub noreply commit email (auto: only when the remote is github.com)')
    c.add_argument('--trailer', help='git trailer line added to commits made by pigeon')
    c.add_argument('--lang', choices=LANGS, help='the language of this mailbox: its README, its PROTOCOL and the invitation, for '
                                                 'somebody who reads another one than you (default: your own, see '
                                                 '`pigeon config set lang`)')
    c.add_argument('--force', action='store_true', help='replace an existing mailbox of the same alias')
    c.set_defaults(fn=cmd_create)

    i = sp.add_parser('invite', help='print the invitation text for the collaborator')
    i.add_argument('alias')
    i.add_argument('--kit-url', help='the git address the collaborator clones the kit from (default: where this copy of '
                                     'the kit was cloned from)')
    i.add_argument('--kit-commit', help='the full hash of the kit commit the collaborator checks out (default: the '
                                        'commit this copy of the kit is at)')
    i.add_argument('--project', help='the first project folder (default: the project of the mailbox, when there is only one)')
    i.add_argument('--lang', choices=LANGS, help='the language of the invitation (default: the language of the mailbox)')
    i.set_defaults(fn=cmd_invite)

    pe = sp.add_parser('peers', help='list / add / set / remove mailboxes')
    pes = pe.add_subparsers(dest='peers_cmd')
    pes.add_parser('list', help='list the mailboxes this machine knows (the default)')
    pa = pes.add_parser('add', help='register an existing clone')
    pa.add_argument('alias')
    pa.add_argument('--clone', required=True, help='the existing git clone')
    pa.add_argument('--me', required=True, help='the name you sign your letters with')
    pa.add_argument('--other', required=True, help='the name the other side signs with')
    pa.add_argument('--role', required=True, choices=('owner', 'guest'),
                    help='owner writes to <project>/outbox, guest writes to <project>/inbox')
    pa.add_argument('--branch', help='default: main')
    pa.add_argument('--id-offset', help='UTC offset of letter ids (default: the one in mailbox.json, else +00:00)')
    pa.add_argument('--seen', help='use an existing seen file (e.g. one the older shell tool maintains)')
    pa.add_argument('--baseline-dir', help='directory with reviewed.sha256 / reviewed.commit')
    pa.add_argument('--deny', help="this mailbox's own extra deny patterns (added to the global list)")
    pa.add_argument('--require-noreply', choices=('auto', 'yes', 'no'),
                    help='check for a GitHub noreply commit email (auto: only when the remote is github.com)')
    pa.add_argument('--trailer', help='git trailer line added to commits made by pigeon')
    pa.add_argument('--force', action='store_true',
                    help='replace a mailbox of the same alias; options you do not repeat keep their old values')
    ps = pes.add_parser('set', help="change one mailbox's own deny list, notification channel, trailer, noreply rule, "
                                    "size limit")
    ps.add_argument('alias')
    g1 = ps.add_mutually_exclusive_group()
    g1.add_argument('--deny', metavar='FILE', help='extra deny patterns for this mailbox only (added to the global list)')
    g1.add_argument('--no-deny', action='store_true', help='remove this mailbox\'s own deny file')
    g2 = ps.add_mutually_exclusive_group()
    g2.add_argument('--notify', metavar='JSON', help="this mailbox's own notification channel")
    g2.add_argument('--no-notify', action='store_true', help='use the global channel again')
    ps.add_argument('--trailer', help='git trailer line added to commits made by pigeon')
    ps.add_argument('--require-noreply', choices=('auto', 'yes', 'no'),
                    help='check for a GitHub noreply commit email (auto: only when the remote is github.com)')
    ps.add_argument('--max-bytes', type=int, metavar='BYTES',
                    help='largest single file this mailbox may send, in bytes (default 50000000 = 50 MB)')
    pr = pes.add_parser('remove', help='forget a mailbox in the config (its clone and state files stay)')
    pr.add_argument('alias')
    pe.set_defaults(fn=cmd_peers)

    cf = sp.add_parser('config', help='show or change settings')
    cfs = cf.add_subparsers(dest='config_cmd')
    cfs.add_parser('show', help='print the whole config as JSON (the default)')
    cfs.add_parser('path', help='print where the config file is')
    cs = cfs.add_parser('set', help='change one setting: lang, default_peer, notify[.x], sentinel[.x]')
    cs.add_argument('key', help='lang, default_peer, notify[.x] or sentinel[.x] (x = a field name)')
    cs.add_argument('value', help='JSON (or a plain string); for lang: %s' % ' or '.join(LANGS))
    cf.set_defaults(fn=cmd_config)

    d = sp.add_parser('doctor', help='check that everything needed is in place')
    d.add_argument('alias', nargs='?')
    d.set_defaults(fn=cmd_doctor)
    v = sp.add_parser('verify', help='check that this copy of the kit is exactly the commit it is at')
    v.set_defaults(fn=cmd_verify)
    dm = sp.add_parser('demo', help='try the whole flow locally in a temporary directory')
    dm.add_argument('--keep', action='store_true', help='keep the temporary directory when the demo is over')
    dm.set_defaults(fn=cmd_demo)

    n = sp.add_parser('new', help='pull and list unread letters')
    n.add_argument('target', nargs='?', help='peer, peer/project, or project when you have one peer')
    n.set_defaults(fn=cmd_new)
    w = sp.add_parser('wait', help='block until there is unread mail (run it in the background)')
    w.add_argument('target', nargs='?')
    w.add_argument('--poll', type=float, default=60.0, help='seconds between fetches (default 60)')
    w.set_defaults(fn=cmd_wait)
    s = sp.add_parser('seen', help='mark letters as read')
    s.add_argument('ids', nargs='*')
    s.add_argument('--all', action='store_true', help='mark every unread letter (limit with --peer / --project)')
    s.add_argument('--peer')
    s.add_argument('--project')
    s.set_defaults(fn=cmd_seen)
    se = sp.add_parser('send', help='send one letter')
    se.add_argument('project', help='[<peer>/]<project>')
    se.add_argument('slug')
    se.add_argument('re', help='id of the letter you answer, or -')
    se.add_argument('body', help='absolute path of the letter text')
    se.add_argument('attachments', nargs='*', help='absolute paths')
    se.add_argument('--peer', help='the mailbox, when the project argument does not name it')
    se.add_argument('--new-project', action='store_true', help='allow a project folder that does not exist yet')
    se.add_argument('--auto', action='store_true', help='a program-composed letter, checked against policy.json')
    se.add_argument('--allow-no-summary', action='store_true',
                    help='send although the first line is not a summary (only after the human agreed)')
    se.add_argument('--allow-internal', action='store_true',
                    help='send although the deny list matched (only after the human approved that exact file)')
    se.add_argument('--allow-clone-path', action='store_true',
                    help='accept files that lie inside a mailbox clone, which normally belong to another collaboration '
                         '(the human decides; a scoped session is refused)')
    se.set_defaults(fn=cmd_send)
    sc = sp.add_parser('scan', help='check files that leave another way the way `send` checks an attachment; sends nothing')
    sc.add_argument('alias', help='the mailbox whose deny list applies')
    sc.add_argument('files', nargs='*', help='absolute paths')
    sc.set_defaults(fn=cmd_scan)
    pu = sp.add_parser('push', help='push letters that were committed but not pushed')
    pu.add_argument('target', nargs='?')
    pu.add_argument('--allow-internal', action='store_true',
                    help='push although the deny list matched in a waiting commit (only after the human looked at exactly '
                         'those files)')
    pu.set_defaults(fn=cmd_push)
    pj = sp.add_parser('projects', help='list projects and unread counts')
    pj.add_argument('target', nargs='?')
    pj.set_defaults(fn=cmd_projects)
    rd = sp.add_parser('review-diff', help='show how steering files changed since the reviewed baseline')
    rd.add_argument('target', nargs='?')
    rd.set_defaults(fn=cmd_review_diff)
    ac = sp.add_parser('accept', help='record the steering files of one commit as reviewed')
    ac.add_argument('target', nargs='?')
    ac.add_argument('--commit', metavar='SHA',
                    help='the commit that `pigeon review-diff` showed (default: origin/<branch> as it is now, without '
                         'fetching anything)')
    ac.set_defaults(fn=cmd_accept)

    sp.add_parser('sentinel', help='the watcher: see `pigeon sentinel -h`', add_help=False)   # handled in main()
    return p


def split_sentinel(argv: List[str]) -> Optional[tuple]:
    """`pigeon [--home H] [--scope S] sentinel <anything>` -> (home, scope, <anything>): the sentinel has its own
    parser, and argparse would trip over an option such as -h that comes right after its name."""
    home = scope = None
    i = 0
    while i < len(argv):
        t = argv[i]
        if t == '--home' and i + 1 < len(argv):
            home, i = argv[i + 1], i + 2
        elif t == '--scope' and i + 1 < len(argv):
            scope, i = argv[i + 1], i + 2
        elif t.startswith('--home='):
            home, i = t[len('--home='):], i + 1
        elif t.startswith('--scope='):
            scope, i = t[len('--scope='):], i + 1
        else:
            break
    if i < len(argv) and argv[i] == 'sentinel':
        return home, scope, argv[i + 1:]
    return None


def main(argv: Optional[List[str]] = None) -> int:
    """Everything pigeon creates (settings, state, logs, the clones it makes) is private to its user: files 0600,
    folders 0700. The umask is set for this run only and handed to what it starts (git, the sentinel)."""
    for stream in (sys.stdout, sys.stderr):              # a terminal without the characters of a language stops no command
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors='backslashreplace')
    previous = os.umask(0o077)
    try:
        return _main(argv)
    except OSError as e:
        if e.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise
        warn('pigeon: %s (%s): make room there, then run the same command again' % (e.strerror, e.filename or 'the disk'))
        return 1
    finally:
        os.umask(previous)


def _main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    sn = split_sentinel(argv)
    if sn:
        from . import sentinel
        return sentinel.main(sn[2], home=sn[0], scope=sn[1])
    parser = build_parser()
    try:
        a = parser.parse_args(argv)
        if not a.cmd:
            parser.print_help()
            return 2
        if a.cmd == 'peers' and not a.peers_cmd:
            a.peers_cmd = 'list'
        return a.fn(a) or 0
    except PigeonError as e:
        warn('pigeon: %s' % e)
        return e.code
    except KeyboardInterrupt:
        return 130
