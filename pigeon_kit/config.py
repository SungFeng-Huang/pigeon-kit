"""Configuration: where things live and who the peers are.

One config file, $PIGEON_HOME/config.json (default ~/.config/pigeon/config.json). It lives outside every clone on
purpose: pulling a mailbox must never be able to change how this tool behaves.

A *peer* is one mailbox relationship: one private git repository shared by exactly two parties. `me` is the name this
side signs its letters with (the GitHub account name, unless another one was asked for), `other` is the name of the
party on the far end. `role` says which side created the repository (its
"owner") because the directory names are written from the owner's point of view:

    <project>/outbox/   letters written by the owner   (owner -> guest)
    <project>/inbox/    letters written by the guest   (guest -> owner)
    <project>/files/    attachments (either side adds files, nobody overwrites)
"""
from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .util import PigeonError, expand, odd_character, parse_offset, read_settings, shown, write_json

CONFIG_VERSION = 1
ALIAS_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,30}\Z')          # \Z, not $: no name may end in a newline
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,38}\Z')             # the name of a side: any GitHub account name fits
PROJECT_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,60}\Z')
RESERVED_PROJECT_NAMES = ('readme.md', 'protocol.md', 'mailbox.json')     # the files `create` puts at the top of a mailbox
IGNORED_PROJECT_SUFFIXES = ('.swp',)       # the `*.<suffix>` patterns of the mailbox's .gitignore that a project name can end in
BRANCH_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,79}\Z')
# The optional trailer of the commits pigeon makes: ONE line, "Token: text" (git's own trailer shape). Nothing else goes
# into the message of a commit, since the commit message is sent on with the letter (and is looked at by the outbound
# checks like the letter is).
# (No space at the end: git strips it from the message it stores, so the line that was checked would not be the line that
# goes out.)
TRAILER_RE = re.compile(r'^[A-Za-z][A-Za-z0-9-]*: [^\x00-\x1f\x7f]{0,199}[^ \x00-\x1f\x7f]\Z')
ROLES = ('owner', 'guest')
NOREPLY_MODES = ('auto', 'yes', 'no')
LANGS = ('en', 'zh-TW')                    # the first one is the default; see `Config.language`
UNNAMED_LANG = 'zh-TW'                     # what a mailbox, or a configuration with mailboxes, is in when it names no language


def check_branch(name: str) -> None:
    """A branch name that git accepts and that cannot be taken for an option or a path trick."""
    if (not BRANCH_RE.match(name or '') or '..' in name or '//' in name or name.endswith('/') or name.endswith('.')
            or any(part.endswith('.lock') for part in name.split('/')) or '/.' in name):
        raise PigeonError('bad branch name %r (English letters, digits, . _ - /; it must start with a letter or a digit)' % name)


def usual_home() -> Path:
    return expand(os.environ.get('XDG_CONFIG_HOME') or '~/.config') / 'pigeon'


def pigeon_home(override: Optional[str] = None) -> Path:
    p = override or os.environ.get('PIGEON_HOME')
    return expand(p) if p else usual_home()


@dataclasses.dataclass
class Peer:
    alias: str
    clone: Path
    me: str
    other: str
    role: str                              # 'owner' | 'guest'
    branch: str = 'main'
    id_offset: str = '+00:00'              # letter ids and times use this UTC offset (a property of the mailbox)
    seen: Optional[Path] = None            # file of read letter ids, default <state>/seen
    baseline_dir: Optional[Path] = None    # holds reviewed.sha256 and reviewed.commit, default <state>
    deny: Optional[Path] = None            # regexes that must not appear in anything we send, default <home>/deny.txt
    require_noreply: str = 'auto'          # 'auto': only for github.com remotes; 'yes'; 'no'
    max_bytes: int = 50_000_000            # per file; GitHub refuses 100 MB, warns at 50 MB
    trailer: str = ''                      # optional git trailer line added to the commits pigeon makes
    notify: Optional[Dict[str, Any]] = None    # this peer's own notification channel (default: the global one)
    state_dir: Path = Path('.')            # filled in by Config; not stored

    @property
    def outgoing(self) -> str:
        return 'outbox' if self.role == 'owner' else 'inbox'

    @property
    def incoming(self) -> str:
        return 'inbox' if self.role == 'owner' else 'outbox'

    @property
    def seen_path(self) -> Path:
        return self.seen or (self.state_dir / 'seen')

    @property
    def baseline_path(self) -> Path:
        return self.baseline_dir or self.state_dir

    @property
    def policy_path(self) -> Path:
        return self.state_dir / 'policy.json'

    def validate(self) -> None:
        if not ALIAS_RE.match(self.alias):
            raise PigeonError('bad peer alias %r (English letters, digits, _ and -; at most 31 characters)' % self.alias)
        for label, v in (('me', self.me), ('other', self.other)):
            if not ID_RE.match(v or ''):
                raise PigeonError('bad name for %s: %r (English letters, digits, _ and -; at most 39 characters)' % (label, v))
        if self.me == self.other:
            raise PigeonError('me and other must differ (both are %r)' % self.me)
        if self.role not in ROLES:
            raise PigeonError('role must be owner or guest, not %r' % self.role)
        if self.require_noreply not in NOREPLY_MODES:
            raise PigeonError('require_noreply must be one of %s' % ', '.join(NOREPLY_MODES))
        check_branch(self.branch)
        parse_offset(self.id_offset)
        if self.max_bytes <= 0:
            raise PigeonError('max_bytes must be positive')
        if self.trailer and (not TRAILER_RE.match(self.trailer) or odd_character(self.trailer)):
            raise PigeonError('bad trailer %r: one line of the form "Token: text" (for example "Co-Authored-By: Name '
                              '<name@example.invalid>"), at most 200 characters of text, no line break, tab or other '
                              'invisible character. It goes into every commit message that pigeon makes, and the commit '
                              'message is sent on with the letter.' % shown(self.trailer, 60))

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            'clone': str(self.clone), 'me': self.me, 'other': self.other, 'role': self.role, 'branch': self.branch,
            'id_offset': self.id_offset, 'require_noreply': self.require_noreply, 'max_bytes': self.max_bytes,
        }
        for k in ('seen', 'baseline_dir', 'deny'):
            v = getattr(self, k)
            if v:
                d[k] = str(v)
        if self.trailer:
            d['trailer'] = self.trailer
        if self.notify:
            d['notify'] = self.notify
        return d

    @staticmethod
    def from_dict(alias: str, d: Dict[str, Any], state_dir: Path) -> 'Peer':
        if not isinstance(d, dict):
            raise PigeonError('config: peer %r is not an object' % alias)
        try:
            p = Peer(alias=alias, clone=expand(d['clone']), me=str(d['me']), other=str(d['other']),
                     role=str(d['role']), branch=str(d.get('branch', 'main')),
                     id_offset=str(d.get('id_offset', '+00:00')),
                     seen=expand(d['seen']) if d.get('seen') else None,
                     baseline_dir=expand(d['baseline_dir']) if d.get('baseline_dir') else None,
                     deny=expand(d['deny']) if d.get('deny') else None,
                     require_noreply=str(d.get('require_noreply', 'auto')),
                     max_bytes=int(d.get('max_bytes', 50_000_000)), trailer=str(d.get('trailer', '')),
                     notify=d['notify'] if isinstance(d.get('notify'), dict) else None, state_dir=state_dir)
        except KeyError as e:
            raise PigeonError('config: peer %r misses the field %s' % (alias, e))
        except (TypeError, ValueError) as e:
            raise PigeonError('config: peer %r has a bad value: %s' % (alias, e))
        p.validate()
        return p


@dataclasses.dataclass
class Config:
    home: Path
    peers: Dict[str, Peer] = dataclasses.field(default_factory=dict)
    lang: Optional[str] = None                 # the language of whoever uses this home (None: nothing said it yet; see `language`)
    default_peer: Optional[str] = None
    notify: Dict[str, Any] = dataclasses.field(default_factory=dict)
    sentinel: Dict[str, Any] = dataclasses.field(default_factory=dict)
    deny_default: Optional[Path] = None
    scope: List[str] = dataclasses.field(default_factory=list)   # peers this process may see (empty: all)

    @property
    def path(self) -> Path:
        return self.home / 'config.json'

    @property
    def language(self) -> str:
        """The language pigeon uses with whoever uses this home: the notifications, what a command says about the next step
        (see texts.py), and the mailboxes they create with the invitations to them, unless `create --lang` says otherwise.
        `pigeon config set lang` is the place where it is chosen."""
        return self.lang or LANGS[0]

    def state_dir(self, alias: str) -> Path:
        return self.home / 'state' / alias

    def deny_path(self) -> Path:
        """The list every outgoing letter is checked against, whoever it goes to."""
        return self.deny_default or (self.home / 'deny.txt')

    def deny_paths(self, peer: Optional[Peer] = None) -> List[Path]:
        """The global list plus, when the peer has its own, that one: a collaboration can only ever add to what
        must not leave, never lift what the global list forbids."""
        return [self.deny_path()] + ([peer.deny] if peer is not None and peer.deny else [])

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {'version': CONFIG_VERSION}
        if self.lang:
            d['lang'] = self.lang
        d['peers'] = {a: p.to_dict() for a, p in sorted(self.peers.items())}
        if self.default_peer:
            d['default_peer'] = self.default_peer
        if self.notify:
            d['notify'] = self.notify
        if self.sentinel:
            d['sentinel'] = self.sentinel
        if self.deny_default:
            d['deny'] = str(self.deny_default)
        return d

    def save(self) -> None:
        if self.scope:
            raise PigeonError('this session is scoped to %s (PIGEON_SCOPE / --scope): changing the configuration '
                              'needs an unscoped shell' % ', '.join(self.scope))
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(self.path, self.to_dict())

    def add_peer(self, peer: Peer, replace: bool = False) -> None:
        peer.state_dir = self.state_dir(peer.alias)
        peer.validate()
        if peer.alias in self.peers and not replace:
            raise PigeonError('peer %r already exists (see `pigeon peers`; use --force to replace it)' % peer.alias)
        self.peers[peer.alias] = peer

    def peer(self, alias: str) -> Peer:
        p = self.peers.get(alias)
        if p is None:
            known = ', '.join(sorted(self.peers)) or '(none yet: run `pigeon join` or `pigeon create`)'
            raise PigeonError('unknown peer %r; configured peers: %s' % (alias, known))
        return p

    # ----------------------------------------------------------------------------------- targets

    def targets(self, arg: Optional[str]) -> List[Tuple[Peer, Optional[str]]]:
        """`peer`, `peer/project` or a bare project name (when one peer is configured) -> [(peer, project)].
        No argument: the default peer, else every peer."""
        if not self.peers:
            raise PigeonError('no peer configured yet: run `pigeon join <repo>` (or `pigeon create`)')
        if not arg:
            if self.default_peer:
                return [(self.peer(self.default_peer), None)]
            return [(p, None) for _, p in sorted(self.peers.items())]
        if '/' in arg:
            alias, proj = arg.split('/', 1)
            if not PROJECT_RE.match(proj):
                raise PigeonError('bad project name %r' % proj)
            return [(self.peer(alias), proj)]
        if arg in self.peers:
            return [(self.peers[arg], None)]
        if len(self.peers) == 1:
            if not PROJECT_RE.match(arg):
                raise PigeonError('bad project name %r' % arg)
            return [(next(iter(self.peers.values())), arg)]
        if self.default_peer:
            return [(self.peer(self.default_peer), arg)]
        raise PigeonError('%r is not a peer and several peers exist (%s): write <peer>/<project>'
                         % (arg, ', '.join(sorted(self.peers))))

    def peer_targets(self, arg: Optional[str]) -> List[Peer]:
        """For commands that act on a whole mailbox (push, review-diff, accept, projects): the argument is a peer,
        never a project, so a mistyped name is an error and not silently taken for something else."""
        if not self.peers:
            raise PigeonError('no peer configured yet: run `pigeon join <repo>` (or `pigeon create`)')
        if not arg:
            if self.default_peer:
                return [self.peer(self.default_peer)]
            return [p for _, p in sorted(self.peers.items())]
        return [self.peer(arg)]

    def one_peer(self, arg: Optional[str]) -> Peer:
        ps = self.peer_targets(arg)
        if len(ps) != 1:
            raise PigeonError('several peers are configured (%s): name one' % ', '.join(p.alias for p in ps))
        return ps[0]

    def one_target(self, arg: Optional[str], peer_opt: Optional[str] = None) -> Tuple[Peer, Optional[str]]:
        """Exactly one peer (and maybe a project). `--peer` wins over what the argument implies."""
        if peer_opt:
            peer = self.peer(peer_opt)
            if arg and '/' in arg:
                a, proj = arg.split('/', 1)
                if a != peer_opt:
                    raise PigeonError('--peer %s contradicts %s' % (peer_opt, arg))
                return peer, proj
            if arg and arg != peer_opt:
                if not PROJECT_RE.match(arg):
                    raise PigeonError('bad project name %r' % arg)
                return peer, arg
            return peer, None
        ts = self.targets(arg)
        if len(ts) != 1:
            raise PigeonError('several peers are configured (%s): name one, e.g. <peer>/<project>'
                             % ', '.join(p.alias for p, _ in ts))
        return ts[0]


def inside_mailbox_clone(p: Path) -> bool:
    """True when `p` itself, or a folder above it, is the clone of a pigeon mailbox: a git work tree with mailbox.json at its top.
    Recognised by what it looks like, so the clone of ANOTHER home (--home / PIGEON_HOME), which this home's
    configuration does not list, counts as well. (A legacy mailbox without mailbox.json is only known by the home
    that registered it.)"""
    for d in (Path(p), *Path(p).parents):
        try:
            if (d / 'mailbox.json').is_file() and (d / '.git').exists():
                return True
        except OSError:
            continue
    return False


MAX_LINKS = 40                  # the system gives up after about as many (ELOOP)


def _links_crossed(path: Path) -> Tuple[List[Path], bool]:
    """The symbolic links that the system follows on its way to `path`, each as the place where the link stands, and
    whether the walk was given up (more than MAX_LINKS of them: a loop). Component by component, as the system does it:
    a link before a `..` is followed first, so the `..` leaves the place the link led to."""
    text = str(path)
    try:
        cur = Path(os.sep) if text.startswith(os.sep) else Path(os.getcwd())
    except OSError:
        cur = Path(os.sep)
    todo = text.split(os.sep)[::-1]                 # what is left to walk, the next component last
    found: List[Path] = []
    while todo:
        part = todo.pop()
        if part in ('', '.'):
            continue
        if part == '..':
            cur = cur.parent
            continue
        nxt = cur / part
        try:
            target = os.readlink(str(nxt)) if nxt.is_symlink() else None
        except OSError:
            target = None
        if target is None:
            cur = nxt
            continue
        found.append(nxt)
        if len(found) > MAX_LINKS:
            return found, True
        if target.startswith(os.sep):
            cur = Path(os.sep)
        todo.extend(target.split(os.sep)[::-1])
    return found, False


def state_path_problem(clones: List[Path], path: Path) -> Optional[str]:
    """Why a seen file or a baseline folder must not be where it is (None: it is fine). pigeon's own state, what you
    have read and what you reviewed, belongs outside every mailbox clone: what the other side pushes could replace it,
    or put a link at its name or at a folder above it. The place is looked at as it is written, as it resolves, and
    link by link on the way: a link that stands in a clone can lead anywhere (it is the other side's to change), so a
    path that goes through one is in the clone all the same, wherever the link happens to lead today."""
    roots = set()
    for c in clones:
        roots.add(Path(os.path.abspath(str(c))))
        roots.add(Path(os.path.realpath(str(c))))

    def in_a_clone(where: Path) -> bool:
        return any(where == r or r in where.parents for r in roots) or inside_mailbox_clone(where)

    for where in {Path(os.path.abspath(str(path))), Path(os.path.realpath(str(path)))}:
        if in_a_clone(where):
            return ('%s lies inside a mailbox clone. What you have read and what you reviewed must stay outside every '
                    'clone: whatever the other side pushes could replace it, or put a link at its name.' % path)
    links, gave_up = _links_crossed(path)
    for link in links:
        if in_a_clone(link):
            return ('%s lies inside a mailbox clone: it leads through the link %s, which stands in one (the other side '
                    'can change where a link in a clone leads). What you have read and what you reviewed must stay '
                    'outside every clone.' % (path, link))
    if gave_up:
        return '%s cannot be followed to its end (more than %d links on the way)' % (path, MAX_LINKS)
    return None


def project_name_problem(name: str) -> Optional[str]:
    """Why `name` cannot be the name of a new project (None: it can). A project is a folder at the top of the mailbox:
    its name must not be the name of a file that the mailbox has there, and must not be one that the .gitignore of a
    mailbox ignores (`*.swp`: git would keep no file of the project, and nothing would say so)."""
    if not PROJECT_RE.match(name):
        return 'bad project name %r' % name
    if name.lower() in RESERVED_PROJECT_NAMES:
        return 'bad project name %r: a mailbox has a file of that name at its top' % name
    if name.lower().endswith(IGNORED_PROJECT_SUFFIXES):
        return ('bad project name %r: the .gitignore of a mailbox ignores names that end in %s, so no file of the '
                'project would be kept' % (name, ' or '.join(IGNORED_PROJECT_SUFFIXES)))
    return None


def all_clone_paths(home: Path) -> List[Path]:
    """Clone directories of every configured peer, scoped or not (used to keep data of one collaboration out of the
    letters of another; the names of the other peers are not revealed)."""
    peers = (read_settings(Path(home) / 'config.json') or {}).get('peers')
    out: List[Path] = []
    for d in (peers if isinstance(peers, dict) else {}).values():
        if isinstance(d, dict) and d.get('clone'):
            out.append(expand(d['clone']))
    return out


def split_scope(text: Optional[str]) -> List[str]:
    return [n.strip() for n in (text or '').split(',') if n.strip()]


def effective_scope(flag: Optional[str], env: Optional[str]) -> List[str]:
    """The peers a process may see. $PIGEON_SCOPE is a ceiling that `--scope` can only narrow: a session that was
    started scoped does not get to widen (or clear) its own scope with an option. (An unscoped shell that gives
    `--scope` simply gets that scope.) This keeps an honest agent inside its collaboration; it is not a defence
    against one that is determined to get out: it can still unset the variable. See PLAYBOOK.md, section 10."""
    wanted, ceiling = split_scope(flag), split_scope(env)
    if flag is None or not ceiling:
        return wanted if flag is not None else ceiling
    if not wanted or any(n not in ceiling for n in wanted):
        raise PigeonError('this session was started with PIGEON_SCOPE=%s: --scope can only narrow that, not widen or '
                          'clear it' % ','.join(ceiling))
    return wanted


def load_config(home: Optional[Path] = None, scope: Optional[str] = None) -> Config:
    """`scope` (or $PIGEON_SCOPE): comma-separated peer aliases. A scoped process sees only those peers, cannot
    change the configuration and cannot name the others. Use it for any session that works with one collaborator.
    A configuration that cannot be read is an error (see read_settings)."""
    home = Path(home) if home else pigeon_home()
    cfg = Config(home=home)
    raw = read_settings(home / 'config.json')
    if raw is None:
        return cfg
    # (`join`, `create` and `peers add` write a language down. Settings with mailboxes and without one are older than that.)
    lang = raw.get('lang')
    if lang in (None, ''):
        lang = UNNAMED_LANG if raw.get('peers') else None
    cfg.lang = lang if lang is None or lang in LANGS else LANGS[0]
    cfg.default_peer = raw.get('default_peer') or None
    cfg.notify = raw.get('notify') if isinstance(raw.get('notify'), dict) else {}
    cfg.sentinel = raw.get('sentinel') if isinstance(raw.get('sentinel'), dict) else {}
    cfg.deny_default = expand(raw['deny']) if raw.get('deny') else None
    peers = raw.get('peers') or {}
    if not isinstance(peers, dict):
        raise PigeonError('config: "peers" must be an object')
    for alias, d in peers.items():
        cfg.peers[alias] = Peer.from_dict(alias, d, cfg.state_dir(alias))
    if cfg.default_peer and cfg.default_peer not in cfg.peers:
        raise PigeonError('config: default_peer %r is not a configured peer' % cfg.default_peer)
    names = effective_scope(scope, os.environ.get('PIGEON_SCOPE', ''))
    if names:
        for n in names:
            if n not in cfg.peers:
                raise PigeonError('PIGEON_SCOPE / --scope names %r, which is not a configured mailbox' % n)
        cfg.peers = {a: p for a, p in cfg.peers.items() if a in names}
        cfg.scope = names
        if cfg.default_peer not in cfg.peers:
            cfg.default_peer = None
    return cfg
