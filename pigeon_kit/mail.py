"""The mailbox operations behind the `pigeon` commands (no argument parsing and no printing in here)."""
from __future__ import annotations

import datetime
import errno
import filecmp
import hashlib
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from .config import (Config, PROJECT_RE, Peer, TRAILER_RE, all_clone_paths, inside_mailbox_clone, project_name_problem,
                     state_path_problem)
from .gitops import Commit, DIFF_LIMIT, PushBlocked, Repo
from .guard import (Finding, KEYFILE_NAME_RE, check_summary, human_size, load_deny, scan_bytes, scan_file, size_finding)
from .letters import (LETTER_ID_RE, SLUG_RE, format_letter, make_id, parse_tree, steering_files)
from .util import (PLAIN_SERVER_RE, PigeonError, address_key, append_text_nofollow, check_plain_path, copy_new, create_new,
                   ensure_plain_dir, for_shell, is_abs, odd_character, on_github, one_line, parse_offset, read_bounded, read_id_set,
                   read_json, redact_text, redact_url, shown, write_new, write_text_atomic)

NOREPLY_SUFFIX = '@users.noreply.github.com'
NOREPLY_RE = re.compile(r'^(?:[0-9]+\+)?([A-Za-z0-9][A-Za-z0-9_-]{0,38})' + re.escape(NOREPLY_SUFFIX) + r'\Z')
ATTACH_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\Z')
RE_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\Z')
OWN_PATH_RE = re.compile(r'^([^/\n]+)/(outbox|inbox|files)/([^/\n]+)\Z')
COMMIT_SHA_RE = re.compile(r'^[0-9a-f]{7,64}\Z')


def repo_of(peer: Peer, background: bool = False) -> Repo:
    return Repo(peer.clone, peer.branch, background=background)


def require_clone(peer: Peer, background: bool = False) -> Repo:
    repo = repo_of(peer, background)
    if not repo.is_repo():
        raise PigeonError('%s: %s is not a git clone (run `pigeon doctor %s`)' % (peer.alias, peer.clone, peer.alias))
    return repo


# ------------------------------------------------------------------------------------------------ reading

def seen_key(project: str, letter_id: str) -> str:
    return '%s/%s' % (project, letter_id)


def is_seen(seen: Set[str], project: str, letter_id: str) -> bool:
    """Whether a letter is marked as read in the seen file. Two projects of one mailbox can hold letters with the same
    id (same slug, same minute), so pigeon writes `<project>/<id>`; a bare `<id>` line (a seen file the older shell
    tool maintains) still counts for every project."""
    return letter_id in seen or seen_key(project, letter_id) in seen


def unread_letters(peer: Peer, paths: List[str], project: Optional[str] = None) -> List[Tuple[str, str]]:
    """(project, letter id) of every letter from the other side that is not marked as read in the seen file."""
    tree = parse_tree(paths)
    seen = read_id_set(peer.seen_path)
    out: List[Tuple[str, str]] = []
    for proj in sorted(tree):
        if project and proj != project:
            continue
        for lid in tree[proj][peer.incoming]:
            if not is_seen(seen, proj, lid):
                out.append((proj, lid))
    return out


def letter_file(peer: Peer, project: str, letter_id: str) -> Path:
    return peer.clone / project / peer.incoming / (letter_id + '.md')


def normalize_id(raw: str) -> str:
    lid = raw.strip().rsplit('/', 1)[-1]
    if lid.endswith('.md'):
        lid = lid[:-3]
    if not LETTER_ID_RE.match(lid):
        raise PigeonError('%r is not a letter id (expected YYYYMMDD-HHMM_slug)' % raw)
    return lid


def split_id(raw: str) -> Tuple[Optional[str], str]:
    """(project or None, letter id) of what a person typed: an id, `<project>/<id>`, or the path of the letter file
    (`.../<project>/<inbox or outbox>/<id>.md`, which is what `pigeon new` prints)."""
    lid = normalize_id(raw)
    parts = raw.strip().split('/')
    project = None
    if len(parts) >= 3 and parts[-2] in ('inbox', 'outbox'):
        project = parts[-3]
    elif len(parts) >= 2:
        project = parts[-2]
    return (project if project and PROJECT_RE.match(project) else None), lid


def mark_seen(peer: Peer, items: List[Tuple[str, str]], clones: Optional[List[Path]] = None) -> List[Tuple[str, str]]:
    """Mark letters as read; `items` are (project, letter id). pigeon's own seen file gets `<project>/<id>` lines. A seen
    file that was named explicitly (`peers add --seen`, shared with the older shell tool, which knows bare ids only)
    gets bare ids, as that tool writes them. `clones`: every mailbox clone there is (the seen file may lie in none of
    them, not only in this peer's); default: this peer's."""
    path = peer.seen_path
    why = state_path_problem(clones if clones is not None else [peer.clone], path)   # in a clone (or behind a link of one)
    if why:
        raise PigeonError('refusing to write the seen file: ' + why)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    have = read_id_set(path)
    keys: List[str] = []
    for proj, lid in items:
        if not is_seen(have, proj, lid):
            key = lid if peer.seen is not None else seen_key(proj, lid)
            keys.append(key)
            have.add(key)
    append_text_nofollow(path, ''.join(k + '\n' for k in keys))      # a link at that name is refused, never written through
    return items


# ------------------------------------------------------------------------------- the reviewed baseline

def load_baseline(peer: Peer) -> Optional[Dict[str, str]]:
    f = peer.baseline_path / 'reviewed.sha256'
    if not f.exists():
        return None
    out: Dict[str, str] = {}
    for ln in f.read_text(encoding='utf-8', errors='replace').splitlines():
        if ' ' in ln:
            sha, _, p = ln.partition(' ')
            out[p.strip()] = sha.strip()
    return out


def steering_changes(peer: Peer, repo: Repo, paths: Optional[List[str]] = None, ref: Optional[str] = None) -> List[str]:
    """`CHANGED <path>` lines for steering files that differ from the reviewed baseline on origin (or at `ref`)."""
    ref = ref or repo.ref
    paths = paths if paths is not None else repo.ls_tree(ref)
    base = load_baseline(peer)
    steer = steering_files(paths)
    if base is None:
        return ['CHANGED (no baseline recorded: review, then `pigeon accept %s`)' % peer.alias] if steer else []
    out = []
    for p in steer:
        try:
            changed = base.get(p) != repo.blob_sha256(p, ref)
        except PigeonError as e:                  # a folder where a file belongs (a submodule), a read error: look at it
            out.append('CHANGED %s (cannot be read: %s)' % (shown(p, 200), shown(str(e), 100)))
            continue
        if changed:
            out.append('CHANGED ' + shown(p, 200))
    present = set(paths)
    for p in sorted(base):
        if p not in present:
            out.append('CHANGED %s (removed)' % shown(p, 200))
    return out


def accept_baseline(peer: Peer, repo: Repo, fetch: bool = False, commit: Optional[str] = None,
                    clones: Optional[List[Path]] = None) -> Tuple[str, int]:
    """Record the steering files of one commit as reviewed: `commit` (what the person looked at, see `review-diff`), or
    origin/<branch> as it is now. Nothing is fetched unless `fetch` says so: a fetch here would let something that
    arrived after the review become "reviewed" without anybody having read it."""
    if fetch and not repo.fetch():
        raise PigeonError('git fetch failed; cannot record a baseline')
    if commit:
        if commit.startswith('-'):
            raise PigeonError('%r is not a commit' % commit)
        head = repo.rev('%s^{commit}' % commit)
        if not head:
            raise PigeonError('%s is not a commit of this clone (run `pigeon review-diff %s` and use the commit it prints)'
                              % (commit, peer.alias))
    else:
        head = repo.rev(repo.ref)
        if not head:
            raise PigeonError('there is no %s in this clone yet; run `pigeon review-diff %s` first' % (repo.ref, peer.alias))
    paths = repo.ls_tree(head)
    steer = steering_files(paths)
    d = peer.baseline_path
    why = state_path_problem(clones if clones is not None else [peer.clone], d)     # in a clone (or behind a link of one)
    if why:
        raise PigeonError('refusing to write the baseline: ' + why)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    lines = ''.join('%s %s\n' % (repo.blob_sha256(p, head), p) for p in steer)       # all read before anything is written
    write_text_atomic(d / 'reviewed.sha256', lines)               # a temporary file with a random name, renamed over:
    write_text_atomic(d / 'reviewed.commit', head + '\n')        # a link at either name is replaced, not written through
    return head[:7], len(steer)


def review_diff(peer: Peer, repo: Repo) -> Tuple[List[str], str, Optional[str]]:
    """(CHANGED lines, unified diff of the steering files since the reviewed commit, the commit that was looked at).
    The commit is what `pigeon accept --commit` should be given: the one the person actually read. When the fetch
    failed, what is shown is the state of the last one that worked, and `repo.last_fetch_problem` says why: the caller
    must tell the person (the review is of an old copy, not of what the other side has now)."""
    repo.fetch()
    head = repo.rev(repo.ref)
    paths = repo.ls_tree(head) if head else repo.ls_tree()
    changed = steering_changes(peer, repo, paths, head)
    cf = peer.baseline_path / 'reviewed.commit'
    base = cf.read_text().strip() if cf.exists() else ''
    diff = ''
    # the files of the baseline too: a steering file that was deleted is part of what must be read
    targets = sorted(set(steering_files(paths)) | set(load_baseline(peer) or {}))
    if base and targets:
        if not COMMIT_SHA_RE.match(base):                # a commit id, nothing that git could take for an option
            diff = '(cannot diff: the recorded commit %s is not a commit id)' % shown(base, 40)
        else:
            try:
                text, cut = repo.diff_text(base, head or repo.ref, targets)
                diff = text + ('\n(the diff is longer than %d bytes and was cut here; read the rest with `git -C %s diff '
                               '%s %s -- <file>`)' % (DIFF_LIMIT, for_shell(peer.clone), base, head or repo.ref) if cut else '')
            except PigeonError as e:
                diff = '(cannot diff against %s: %s)' % (base[:7], shown(str(e), 200))
    return changed, diff, head


# -------------------------------------------------------------------------------------------------- sending

def github_account(email: Optional[str]) -> Optional[str]:
    """The GitHub account name in a noreply address, `12345+name@...` or the older `name@...` (None: it is not one)."""
    m = NOREPLY_RE.match(email or '')
    return m.group(1) if m else None


def noreply_problem(peer: Peer, repo: Repo, rerun: Optional[str] = None) -> Optional[str]:
    """What is wrong with the commit identity of this clone (None: nothing); see identity_problem."""
    return identity_problem(repo, peer.require_noreply, peer.alias, peer.clone, rerun)


def push_address_problem(repo: Repo) -> Optional[str]:
    """Why a push of this clone does not go where the checks look (None: it does). What pigeon looks at before it
    pushes is what origin/<branch>, as fetched from the fetch address, does not have yet. A push address that leads to
    another repository would get everything THAT repository lacks, the history of the fetch side included, and would
    escape the identity rule of the fetch side's host. A mailbox is one repository: one address for both (the protocol
    may differ: https for one and ssh for the other is the same repository)."""
    fetch = repo.remote_url(raw=True)
    pushes = repo.push_urls(raw=True)
    if fetch and not pushes:                    # git did not say where a push goes: that is not "the same place"
        return ('git could not tell where a push of this clone goes (`git -C %s remote get-url --push origin` said nothing), '
                'so pigeon cannot check that it goes to the repository it fetches from. Look at the remote yourself: '
                '`git -C %s remote -v`.' % (for_shell(repo.path), for_shell(repo.path)))
    other = [p for p in pushes if address_key(p) != address_key(fetch)] if fetch else []
    if not other:
        return None
    return ('this clone fetches from %s but pushes to %s. That is not the same repository, so what pigeon checks (the '
            'commits that %s does not have yet) is not what a push would send there. A mailbox is one repository: use one '
            'address for both, `git -C %s remote set-url origin <address>` and `git -C %s config --unset-all '
            'remote.origin.pushurl`.' % (shown(redact_url(fetch), 300), ', '.join(shown(redact_url(p), 300) for p in other),
                                         repo.ref, for_shell(repo.path), for_shell(repo.path)))


def noreply_needed(repo: Repo, mode: str) -> bool:
    """Whether commits of this clone must carry a GitHub noreply address: always with `yes`, never with `no`, and with
    `auto` when the remote (the address that is fetched from, or any that is pushed to) is on GitHub, whatever this
    machine calls it. A name that no server can have counts as GitHub: where that leads to is not known, and an address
    that is in the history stays there."""
    if mode == 'no':
        return False
    return mode == 'yes' or any(on_github(h) or not PLAIN_SERVER_RE.match(h) for h in repo.remote_hosts())


def identity_problem(repo: Repo, mode: str, alias: str, clone: Path, rerun: Optional[str] = None,
                     conf: Optional[Dict[str, str]] = None) -> Optional[str]:
    """What is wrong with the commit identity of a clone (None: nothing), or, with `conf`, what would be wrong with it if
    it had these git settings. `rerun` is the command (`pigeon join`) whose --git-email option sets the identity: then the
    advice is to run it again with the right address, because fixing the clone by hand would be overwritten by the old
    --git-email of the same command. The identity checked is the one git will really use (`git var`): the GIT_AUTHOR_EMAIL
    and GIT_COMMITTER_EMAIL variables of the environment win over the clone's user.email."""
    if not noreply_needed(repo, mode):
        return None
    bad = sorted({e for e in repo.identity(conf).values() if not e.endswith(NOREPLY_SUFFIX)})
    if not bad:
        return None
    email = ' and '.join(repr(e or '(none)') for e in bad)
    why = ('the clone commits as %s, which is not a GitHub noreply address, and every commit is visible for good to '
           'anybody who can read the repository.' % email)
    env_set = [v for v in ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL') if os.environ.get(v)]
    if env_set:
        why += (' The environment variable %s is set and overrides the clone\'s user.email: unset it, or set it to the '
                'noreply address, before you run pigeon.' % ' / '.join(env_set))
    addr = '"<id>+<github-name>@users.noreply.github.com"'
    look = '(your address is listed at https://github.com/settings/emails)'
    if rerun:
        return ('%s Run the same `%s` command again with --git-email %s %s, or with --require-noreply no if you '
                'really want your own address in the history.' % (why, rerun, addr, look))
    return ('%s Fix it with:\n  git -C %s config user.email %s\n%s, or run `pigeon peers set %s --require-noreply '
            'no` if you really want your own address in the history.' % (why, for_shell(clone), addr, look, alias))


def check_auto(peer: Peer, slug: str, body: str, attachments: List[str]) -> Optional[str]:
    """Rules for a letter a program composed from fixed fields (`pigeon send --auto`). They live in the peer's
    policy.json, which only the human edits: {"auto": {"allow": true, "slug_prefix": "status-auto",
    "line_regexes": ["..."], "max_body_bytes": 800, "attachments": false}}. A value of the wrong type is an error,
    never a guess: `"allow": "false"` must not read as true."""
    raw = read_json(peer.policy_path, {})
    pol = raw.get('auto') if isinstance(raw, dict) else None
    if not isinstance(pol, dict) or pol.get('allow') is not True:
        return 'automatic letters are not enabled for %s: %s has no "auto" section with "allow": true' % (
            peer.alias, peer.policy_path)
    prefix = pol.get('slug_prefix') or 'status-auto'
    if not isinstance(prefix, str):
        return 'policy "auto": "slug_prefix" must be a string'
    limit = pol.get('max_body_bytes', 800)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        return 'policy "auto": "max_body_bytes" must be a whole number of bytes'
    if 'attachments' in pol and not isinstance(pol['attachments'], bool):
        return 'policy "auto": "attachments" must be true or false'
    regexes = pol.get('line_regexes') or []
    if not isinstance(regexes, list) or not all(isinstance(r, str) for r in regexes):
        return 'policy "auto": "line_regexes" must be a list of strings'
    if not slug.startswith(prefix):
        return 'an automatic letter must have a slug that starts with %r' % prefix
    if attachments and not pol.get('attachments'):
        return 'automatic letters carry no attachments under this policy'
    if len(body.encode('utf-8')) > limit:
        return 'the automatic letter is longer than the policy allows (%s bytes)' % limit
    pats = []
    for r in regexes:
        try:
            pats.append(re.compile(r))
        except re.error as e:
            return 'policy line_regexes has an invalid pattern: %s' % e
    if not pats:
        return 'policy "auto" needs "line_regexes": the only line formats an automatic letter may contain'
    for n, ln in enumerate((l for l in body.splitlines() if l.strip()), start=1):
        if not any(p.fullmatch(ln) for p in pats):
            return 'line %d of the automatic letter does not match any format the policy allows' % n
    return None


def _is_own_addition(peer: Peer, status: str, path: str) -> bool:
    """Whether a change in the commits waiting to be pushed is what `send` makes: a new letter of ours, or a new
    attachment. Nothing else is ever added by pigeon, and nothing is ever modified or deleted."""
    if status != 'A':
        return False
    m = OWN_PATH_RE.match(path)
    if not m or not PROJECT_RE.match(m.group(1)):
        return False
    kind, name = m.group(2), m.group(3)
    if kind == 'files':
        return bool(ATTACH_NAME_RE.match(name)) and not name.startswith('.tmp_')
    return kind == peer.outgoing and name.endswith('.md') and bool(LETTER_ID_RE.match(name[:-3]))


CHANGE_WORDS = {'A': 'adds', 'M': 'changes', 'D': 'deletes', 'T': 'changes the type of'}


def _commit_problem(peer: Peer, c: Commit, noreply: bool) -> Optional[str]:
    """Why a commit that waits to be pushed is not one that `send` made (None: it is). `send` makes exactly this: one
    commit, with the message "<me>: <letter id>", that adds one letter of ours and the attachments of that letter, as
    plain files, and nothing else. (Every commit is looked at by itself: one that adds something and a later one that
    takes it out again are both pushed.)"""
    if len(c.parents) != 1:
        return 'is a merge commit, or has no parent'
    if not c.changes:
        return 'changes nothing'
    letters: List[str] = []
    projects: Set[str] = set()
    for status, path, mode in c.changes:
        if not _is_own_addition(peer, status, path):
            return '%s %s%s' % (CHANGE_WORDS.get(status, 'changes'), shown(path, 60),
                                ', which is not a letter or an attachment that pigeon writes' if status == 'A' else '')
        if mode != '100644':
            return 'adds %s as something other than a plain file (mode %s)' % (shown(path, 60), mode)
        m = OWN_PATH_RE.match(path)
        assert m is not None
        projects.add(m.group(1))
        if m.group(2) == peer.outgoing:
            letters.append(m.group(3)[:-3])
    if len(letters) != 1 or len(projects) != 1:
        return 'does not add exactly one letter of one project'
    expected = '%s: %s' % (peer.me, letters[0])
    lines = (c.message[:-1] if c.message.endswith('\n') else c.message).split('\n')
    if lines[0] != expected:
        return 'has the message %r, not %r' % (shown(lines[0], 60), expected)
    if len(lines) > 1 and not (len(lines) == 3 and not lines[1] and TRAILER_RE.match(lines[2])
                               and not odd_character(lines[2])):
        # the message goes to the other side with the commit: it is the subject and at most one trailer line, nothing else
        return 'has more in its message than "%s" and one trailer line: %r' % (expected, shown(' / '.join(lines[1:]), 60))
    if noreply:
        bad = sorted({e for e in (c.author, c.committer) if not e.endswith(NOREPLY_SUFFIX)})
        if bad:
            return 'was made by %s, which is not a GitHub noreply address' % ' and '.join(repr(e or '(none)') for e in bad)
    return None


def _content_problems(cfg: Config, peer: Peer, repo: Repo, commits: List[Commit]) -> Tuple[List[str], List[str]]:
    """(hard, deny-list) findings of the outbound checks for the files that the waiting commits add, read from the
    commits themselves and not from the working tree: what is pushed is what is in them."""
    deny = load_deny(cfg.deny_paths(peer))
    hard: List[str] = []
    soft: List[str] = []
    stage = Path(tempfile.mkdtemp(prefix='pigeon-push-'))
    try:
        for c in commits:
            for f in scan_bytes('the commit message', c.message.encode('utf-8', 'replace'), deny):
                (soft if f.kind == 'deny' else hard).append('commit %s, %s' % (c.sha[:7], one_line(f.msg)))
            for _status, path, _mode in c.changes:
                name = path.rsplit('/', 1)[-1]
                dest = Path(tempfile.mkdtemp(dir=str(stage))) / name            # the real name: the checks look at it
                if repo.export_blob(path, c.sha, dest, peer.max_bytes):
                    found = [size_finding(name, peer.max_bytes + 1, peer.max_bytes)]
                else:
                    found = [f for f in scan_file(str(dest), deny, peer.max_bytes) if f.kind != 'note']   # said by `send`
                for f in found:                 # (one line each: a name in an archive is the other side's, or anybody's)
                    (soft if f.kind == 'deny' else hard).append('commit %s, %s' % (c.sha[:7], one_line(f.msg)))
    finally:
        shutil.rmtree(str(stage), ignore_errors=True)
    return hard, soft


def unpushed_problem(cfg: Config, peer: Peer, repo: Repo, allow_internal: bool = False,
                     advice: bool = True) -> Optional[str]:
    """What is wrong with the commits that wait to be pushed (None: nothing). pigeon pushes what it made itself, one
    commit for each letter, and nothing else: a commit somebody made by hand in the clone (a draft, a changed file, a
    letter that never went through the outbound checks) would otherwise ride along with the next letter. And what
    pigeon made is checked again, from the commits themselves, by the same outbound checks as at the time of sending."""
    try:
        commits = repo.unpushed_commits()
    except PigeonError as e:
        return str(e)
    noreply = noreply_needed(repo, peer.require_noreply)
    odd = ['%s %s' % (c.sha[:7], why) for c in commits for why in [_commit_problem(peer, c, noreply)] if why]
    if odd:
        listed = '; '.join(odd[:5]) + (' ...' if len(odd) > 5 else '')
        text = ('the clone holds commits that are not letters or attachments sent by pigeon (%s), so nothing was pushed: '
                'pigeon pushes only what it made itself, one commit for each letter.' % listed)
        if advice:           # (not right after a commit that was taken back: there is nothing left to look at)
            text += (' See what they are with `git -C %s log -p --cc %s..HEAD` and `git -C %s diff --stat %s HEAD`, and undo '
                     'them yourself. What is meant to go out goes as a letter: copy it out of the clone and use `pigeon '
                     'send` (a push by hand would skip the outbound checks).'
                     % (for_shell(peer.clone), repo.ref, for_shell(peer.clone), repo.ref))
        return text
    if not commits:
        return None
    try:
        hard, soft = _content_problems(cfg, peer, repo, commits)
    except PigeonError as e:
        return str(e)
    refused = hard + ([] if allow_internal else soft)
    if not refused:
        return None
    return ('commits that wait to be pushed hold what the outbound checks refuse, so nothing was pushed:\n  %s\n'
            'These are the checks of `pigeon send`, made again: what is pushed is what is in the commits, not what was '
            'looked at when they were made.%s' % ('\n  '.join(refused[:10]) + ('\n  ...' if len(refused) > 10 else ''),
                                                  ' Only after the human has looked at exactly these files and agreed: '
                                                  '`pigeon push %s --allow-internal`.' % peer.alias
                                                  if soft and not hard else ''))


def push_gate(cfg: Config, peer: Peer, repo: Repo, allow_internal: bool = False) -> Optional[str]:
    """What stops a push of this clone right now (None: nothing). It is asked again after every pull that goes before a
    push: the pull can change what is about to be sent (a rebase puts the commits on a new base, and hooks run), so what
    was checked a moment ago is not what a push would send."""
    if repo.current_branch() != peer.branch:
        return 'the clone is on branch %r, not %r' % (repo.current_branch() or '(detached)', peer.branch)
    return (noreply_problem(peer, repo) or push_address_problem(repo)
            or unpushed_problem(cfg, peer, repo, allow_internal))


def made_commit_problem(cfg: Config, peer: Peer, repo: Repo, before: Optional[str], rel: List[str],
                        sources: Dict[Path, Path], root: Path, allow_internal: bool = False) -> Optional[str]:
    """What is wrong with the commit that `send` has just made (None: nothing). `git commit` runs the hooks and the
    filters of the clone, and `git commit -- <paths>` reads the work tree a second time, so the commit is looked at
    again once it exists: its files are the bytes that were checked, it is one commit on top of the one before, and it
    passes what every commit passes before it is pushed (one letter of ours, its message, the outbound checks of every
    file in it, whoever put the file there)."""
    held = repo.committed_blob_ids(rel)
    for made, checked in sources.items():
        name = str(made.relative_to(root))
        if held.get(name) != repo.hash_raw(str(checked)):
            return ('the commit holds %s differently from the bytes that were checked (a hook or a filter of this clone '
                    'changes a file while it is committed).' % shown(name, 80))
    if before is not None:
        parents = repo.run('rev-list', '--parents', '-n', '1', 'HEAD', check=False).stdout.split()
        if parents[1:] != [before]:
            return ('HEAD is not the one commit that was made on top of the commit before it (a hook of this clone makes '
                    'or changes commits).')
    return unpushed_problem(cfg, peer, repo, allow_internal, advice=False)


def not_taken_back_message(peer: Peer, repo: Repo, before: Optional[str], rel: List[str], hooks: str = '') -> str:
    """What the person is told when a commit that pigeon made could not be taken back, or when its files could not be
    taken out of the index again: what stays in the clone, that nothing was sent, why a later `pigeon push` is not to be
    trusted with it, and the one command that undoes it by hand (`reset` without `--soft` moves the branch and the
    index together; a mailbox clone is not a place where a person keeps something staged, and the pull before every
    letter unstages it anyway). The clone is quoted for a shell. The files are not all listed one by one (a long name
    would be cut, and a list can be wrong): `git status` lists them."""
    said = shown(repo.last_take_back_problem or 'it was interrupted', 200)
    names = ', '.join(shown(p, 80) for p in rel[:6]) + (' and %d more' % (len(rel) - 6) if len(rel) > 6 else '')
    undo = ('To undo it yourself: `git -C %s reset -q %s` (this changes no file in the work tree). `git -C %s status '
            '--short` then lists what is left: delete the files of this letter, and nothing else that is marked `??`.'
            % (for_shell(peer.clone), before or 'HEAD~1', for_shell(peer.clone)))
    hint = hooks + ' ' if hooks else ''
    if repo.last_take_back_undone:
        return ('The commit was taken back (the branch is where it was), but %s. The files of the letter stay in the clone '
                'and may be staged still: %s. Nothing was sent, and nothing will be: there is no commit any more. %s%s'
                % (said, names, hint, undo))
    return ('The commit could NOT be taken back (%s), so it and the files of the letter stay in the clone: %s. Nothing '
            'was sent. Do not push it as it is: a later `pigeon push` looks at a commit by what it holds (the shape, the '
            'identity, the content), not against the bytes that were checked now, so it can let this one through. %s%s'
            % (said, names, hint, undo))


def report_stay(ex: Optional[BaseException], message: str) -> None:
    """A commit that stays in the clone has to be said, whatever stopped the command: a PigeonError carries the words in
    its own message; anything else (an interrupt, an unexpected error; None) gets them on standard error."""
    if isinstance(ex, PigeonError):
        ex.args = ('%s\n%s' % (ex.args[0] if ex.args else ex, message),)
    else:
        print(message, file=sys.stderr)


def clone_roots(cfg: Config, peer: Peer) -> List[Path]:
    """Where the mailbox clones of this machine are, those of the other collaborations included."""
    try:
        return [c.resolve() for c in all_clone_paths(cfg.home)] + [peer.clone.resolve()]
    except (OSError, RuntimeError):                                 # (a link that leads in a circle; no path of another mailbox is shown)
        raise PigeonError('cannot tell where the mailbox clones of this machine are (a link that leads in a circle?): '
                          'run `pigeon doctor`') from None


def in_a_clone(rf: Path, clones: List[Path]) -> bool:
    """What lies inside a mailbox clone belongs to a collaboration (the other side's letters and attachments, our own
    history). A letter to one collaborator must never carry files out of another one's clone, and nothing else must.
    `rf`: the path with its links followed."""
    return any(rf == c or c in rf.parents for c in clones) or inside_mailbox_clone(rf)


SCAN_COPY_LIMIT = 500_000_000      # bytes of one file that `pigeon scan` reads


class Scanned(NamedTuple):
    path: str
    sha256: str                    # of the bytes that were checked; '' when the file was not read as a whole
    size: int
    findings: List[Finding]


def read_once(src: str, dst: Path, limit: int) -> Tuple[int, str]:
    """Copy the regular file `src` to the new file `dst` through ONE open descriptor, reading `limit` + 1 bytes at most: (how
    many bytes, their sha256). More than `limit`: the file is larger than that, and there is no sha256; when its size says so
    at the start, nothing is read and `dst` is not made. A file that grows while it is read fills no disk, and what is hashed
    is what is copied."""
    fd = os.open(src, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))    # (a pipe: no waiting)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PigeonError('not a file: %s' % one_line(src))
        if st.st_size > limit:
            return st.st_size, ''
        h, n = hashlib.sha256(), 0
        with os.fdopen(create_new(dst), 'wb') as fout:
            while n <= limit:
                chunk = os.read(fd, min(1 << 20, limit + 1 - n))
                if not chunk:
                    break
                fout.write(chunk)
                h.update(chunk)
                n += len(chunk)
        return n, (h.hexdigest() if n <= limit else '')
    finally:
        os.close(fd)


def scan_files(cfg: Config, peer: Peer, paths: List[str]) -> List[Scanned]:
    """What `send` checks in an attachment, for files that leave another way than in a letter (an upload, a shared folder):
    a name that looks like key material, and in the name and in the file the secret formats and the deny lists that apply to
    this mailbox, archives, Office files and PDF files looked into. Nothing is sent and nothing is written to the mailbox.

    As in `send`, what is checked is one copy: every file is read ONCE, into a private folder, and the sha256 that is
    returned is that of the copy. A file with that sha256 is the file that was checked, whatever happens to the source
    afterwards."""
    real: Dict[str, Path] = {}                                    # each path with its links followed, ONCE: what is looked at
    for f in paths:                                                # for the clones is what is opened
        if not is_abs(f):
            raise PigeonError('paths must be absolute (start with /): %s' % one_line(f))
        if not os.path.isfile(f):
            raise PigeonError('not a file: %s' % one_line(f))
        try:
            real[f] = Path(f).resolve()
        except (OSError, RuntimeError):
            raise PigeonError('could not read %s (a link that leads in a circle?): no file has a result' % one_line(f)) from None
    clones = clone_roots(cfg, peer)
    for f in paths:
        if in_a_clone(real[f], clones):
            raise PigeonError('blocked: %s is inside a mailbox clone. Files there belong to a collaboration; whether this '
                              'one may go anywhere else is for the human to decide.' % one_line(f))
    deny = load_deny(cfg.deny_paths(peer))
    results: List[Scanned] = []
    try:
        stage = Path(tempfile.mkdtemp(prefix='pigeon-scan-'))     # private (0700): nobody else can change what is in it
    except OSError as e:
        raise PigeonError('no folder for the copies could be made (%s): no file has a result'
                          % one_line(e.strerror or e)) from None
    try:
        for f in paths:
            name = os.path.basename(f)
            if KEYFILE_NAME_RE.match(name):                         # (not read: the name says enough)
                results.append(Scanned(f, '', 0, [Finding('name', '%s: the file name looks like key material' % name)]))
                continue
            try:
                folder = Path(tempfile.mkdtemp(dir=str(stage)))
                copy = folder / name                                # the real name: the checks look at it
                size, digest = read_once(str(real[f]), copy, SCAN_COPY_LIMIT)
                if size > SCAN_COPY_LIMIT:
                    found = [Finding('size', '%s: larger than the %s that `pigeon scan` reads of a file'
                                     % (name, human_size(SCAN_COPY_LIMIT)))]
                else:
                    # The name goes along to where the file goes: `send` checks it as part of the letter's header.
                    found = [Finding(x.kind, 'the file name ' + ('matches your deny list' if x.kind == 'deny' else
                                                                 'looks like a key or token'))
                             for x in scan_bytes('the file name', name.encode('utf-8', 'surrogateescape'), deny)]
                    found += scan_file(str(copy), deny, SCAN_COPY_LIMIT)
            except OSError as e:
                if e.errno in (errno.ENOSPC, errno.EDQUOT):         # (said here: main() would print the name as it is)
                    raise PigeonError('no room for a copy of %s in %s: make room there, then run the same command again'
                                      % (one_line(f), one_line(stage.parent))) from None
                raise PigeonError('could not read or copy %s (%s): no file has a result'
                                  % (one_line(f), one_line(e.strerror or e))) from None
            results.append(Scanned(f, digest, size, found))
            shutil.rmtree(str(folder), ignore_errors=True)          # one copy at a time: many big files need room for one
    finally:
        shutil.rmtree(str(stage), ignore_errors=True)
        if os.path.lexists(str(stage)):
            print('pigeon: the copies in %s could not be removed: remove that folder' % one_line(stage), file=sys.stderr)
    return results


def send_letter(cfg: Config, peer: Peer, project: str, slug: str, re_id: Optional[str], body_path: str,
                attach_paths: List[str], *, new_project: bool = False, auto: bool = False,
                allow_no_summary: bool = False, allow_internal: bool = False, allow_clone_path: bool = False,
                now: Optional[float] = None) -> Tuple[str, Path]:
    """Check everything, write one letter, commit it and push. Returns (letter id, path of the letter file).

    What is checked is what is sent: every source file is read ONCE, into a private folder, and from then on only that
    copy is checked and sent (the letter text is checked as the bytes that will be written). A file that changes
    between the check and the send therefore cannot slip anything past the outbound checks."""
    repo = require_clone(peer)
    if not SLUG_RE.match(slug):
        raise PigeonError('bad slug %r (English letters, digits, . _ - ; start with a letter or digit)' % slug)
    if not PROJECT_RE.match(project):
        raise PigeonError('bad project name %r' % project)
    if re_id is not None and not RE_ID_RE.match(re_id):
        raise PigeonError('bad letter id for re: %r' % re_id)
    if repo.current_branch() != peer.branch:
        raise PigeonError('the clone is on branch %r, not %r; refusing to send from there'
                         % (repo.current_branch() or '(detached)', peer.branch))
    problem = noreply_problem(peer, repo)
    if problem:
        raise PigeonError('blocked: ' + problem)
    problem = push_address_problem(repo)
    if problem:
        raise PigeonError('blocked: ' + problem)
    for f in [body_path] + attach_paths:
        if not is_abs(f):
            raise PigeonError('paths must be absolute (start with /): %s' % f)
        if not os.path.isfile(f):
            raise PigeonError('not a file: %s' % f)
    if not allow_clone_path:
        clones = clone_roots(cfg, peer)
        for f in [body_path] + attach_paths:
            if in_a_clone(Path(f).resolve(), clones):
                raise PigeonError('blocked: %s is inside a mailbox clone. Files there belong to a collaboration, and a '
                                  'letter to one collaborator must not carry them to another. Only if the human '
                                  'decided that this exact file may go to this collaborator: pass --allow-clone-path '
                                  '(or send a copy kept in a working directory of your own).' % f)
    names = [os.path.basename(a) for a in attach_paths]
    for n in names:
        if KEYFILE_NAME_RE.match(n):
            raise PigeonError('blocked: the attachment name %r looks like key material' % n)
        if not ATTACH_NAME_RE.match(n) or n.startswith('.tmp_'):
            raise PigeonError('attachment name %r: use English letters, digits, . _ - only (rename the file)' % n)
    if len(set(names)) != len(names):
        raise PigeonError('two attachments have the same file name')

    tz = parse_offset(peer.id_offset)
    when = now if now is not None else time.time()
    letter_id = make_id(slug, when, tz)
    time_str = datetime.datetime.fromtimestamp(when, tz).strftime('%Y-%m-%d %H:%M:%S %z')
    ltype = 'issue' if slug.startswith('issue-') else None
    body_name = os.path.basename(body_path)
    stage = Path(tempfile.mkdtemp(prefix='pigeon-send-'))         # private (0700): nobody else can change what is in it
    try:
        findings: List[Finding] = []
        body: Optional[str] = None
        body_size = os.path.getsize(body_path)
        if body_size > peer.max_bytes:
            findings.append(size_finding(body_name, body_size, peer.max_bytes))
        else:
            try:
                body = read_bounded(body_path, peer.max_bytes).decode('utf-8-sig')
            except UnicodeDecodeError:
                raise PigeonError('the body must be UTF-8 text: %s' % body_path)
            body = body.replace('\r\n', '\n').replace('\r', '\n')       # the letter is written with LF line ends
            if not allow_no_summary:
                s = check_summary(body)
                if s:
                    raise PigeonError(s)
            if auto:
                s = check_auto(peer, slug, body, attach_paths)
                if s:
                    raise PigeonError(s)
        deny = load_deny(cfg.deny_paths(peer))
        commit_message = '%s: %s' % (peer.me, letter_id) + ('\n\n' + peer.trailer if peer.trailer else '')
        findings += scan_bytes('the commit message', commit_message.encode('utf-8'), deny)      # goes out with the letter
        if KEYFILE_NAME_RE.match(body_name):
            findings.append(Finding('name', '%s: the file name looks like key material' % body_name))
        staged: List[Path] = []
        for src, n in zip(attach_paths, names):
            size = os.path.getsize(src)
            if size > peer.max_bytes:
                findings.append(size_finding(n, size, peer.max_bytes))
                continue
            dst = stage / n
            copy_new(src, dst)
            staged.append(dst)
            findings += scan_file(str(dst), deny, peer.max_bytes)       # the copy: its name is the attachment's name
        letter_bytes = b''
        if body is not None:
            text = format_letter(letter_id, peer.me, peer.other, project, re_id, ltype, names, time_str, body, auto=auto)
            header = format_letter(letter_id, peer.me, peer.other, project, re_id, ltype, names, time_str, '', auto=auto)
            letter_bytes = text.encode('utf-8')
            findings += scan_bytes(body_name, body.encode('utf-8'), deny)
            findings += scan_bytes('(letter header: slug, names, project)', header.encode('utf-8'), deny)
            if len(letter_bytes) > peer.max_bytes:                       # the header counts: it is part of the file
                findings.append(size_finding('the letter (with its header)', len(letter_bytes), peer.max_bytes))
        hard = [x for x in findings if x.kind not in ('deny', 'note')]
        soft = [x for x in findings if x.kind == 'deny']
        if hard or (soft and not allow_internal):
            msg = 'blocked by the outbound checks:\n  ' + '\n  '.join(one_line(x.msg) for x in hard + soft)
            if soft and not hard:
                msg += ('\nMask these, or -- only after the human has looked at exactly this file and agreed -- '
                        'rerun with --allow-internal (or PIGEON_ALLOW_INTERNAL=1).')
            raise PigeonError(msg)
        for x in findings:
            if x.kind == 'note':
                print('note: ' + one_line(x.msg), file=sys.stderr)
        letter_copy = stage / '.letter-bytes'            # the exact bytes that were checked, to compare with what git stores
        write_new(letter_copy, letter_bytes)

        root = peer.clone
        created: List[Path] = []
        sources: Dict[Path, Path] = {}                   # what was created -> the private copy whose bytes were checked
        tmp_letter: Optional[str] = None
        with repo.lock():
            repo.pull()
            problem = unpushed_problem(cfg, peer, repo, allow_internal)
            if problem:
                raise PigeonError('blocked: ' + problem)
            tree = parse_tree(repo.ls_tree('HEAD'))
            proj_dir = root / project
            check_plain_path(root, proj_dir)
            if project not in tree:                  # (an empty folder of that name in the work tree is no project yet)
                if not new_project and not proj_dir.is_dir():
                    raise PigeonError('no project %r in this mailbox (known: %s). Use --new-project to start a new one.'
                                     % (project, ', '.join(sorted(tree)) or 'none'))
                problem = project_name_problem(project)
                if problem:
                    raise PigeonError(problem)
            out_dir = proj_dir / peer.outgoing
            msg_path = out_dir / (letter_id + '.md')
            check_plain_path(root, msg_path)
            if os.path.lexists(str(msg_path)):
                raise PigeonError('a letter with this name already exists: %s (wait a minute or change the slug)' % msg_path)
            if re_id and project in tree and re_id not in tree[project][peer.incoming] \
                    and re_id not in tree[project][peer.outgoing]:
                print('warning: %s is not a letter of project %s (sending anyway)' % (re_id, project))
            keep_files = False                   # True as soon as a commit can hold them, until it is certain that none does

            def commit_is_gone(ex: Optional[BaseException], hooks: str = '') -> bool:
                """Something went wrong while a commit that holds the files can exist (`git commit` can move the branch and
                still fail: a hook after it, a time limit, an interrupt). True: there is none, git made none or it was taken
                back, and the files may go. Otherwise the commit stays with its files, and that is said, also when an
                interrupt arrives while it is being taken back."""
                nonlocal keep_files
                try:
                    keep_files = repo.head_moved(before) and not repo.take_back(before)
                except BaseException:
                    report_stay(None, not_taken_back_message(peer, repo, before, rel, hooks))
                    raise
                if keep_files:
                    report_stay(ex, not_taken_back_message(peer, repo, before, rel, hooks))
                return not keep_files

            try:
                ensure_plain_dir(root, proj_dir / 'files')
                ensure_plain_dir(root, out_dir)
                for copy, n in zip(staged, names):
                    dst = proj_dir / 'files' / n
                    if os.path.lexists(str(dst)):
                        if os.path.islink(str(dst)) or not os.path.isfile(str(dst)) \
                                or not filecmp.cmp(str(copy), str(dst), shallow=False):
                            raise PigeonError('files/ already has a different file named %s; use another name' % n)
                    else:
                        copy_new(copy, dst)
                        created.append(dst)
                        sources[dst] = copy
                fd, tmp_letter = tempfile.mkstemp(prefix='.tmp_', suffix='.md', dir=str(out_dir))
                with os.fdopen(fd, 'wb') as f:
                    f.write(letter_bytes)
                os.replace(tmp_letter, str(msg_path))
                tmp_letter = None
                created.append(msg_path)
                sources[msg_path] = letter_copy
                rel = [str(p.relative_to(root)) for p in created]
                repo.add(*rel)
                stored = repo.staged_blob_ids(rel)
                for made, checked in sources.items():
                    name = str(made.relative_to(root))
                    if stored.get(name) != repo.hash_raw(str(checked)):
                        raise PigeonError('blocked: git would store %s differently from the bytes that were checked (a '
                                          'rule in .gitattributes, or a filter, changes a file on its way into the '
                                          'repository; a line-ending rule is the usual one). Nothing was sent. See '
                                          '`git -C %s check-attr -a -- %s`.' % (shown(name, 80), for_shell(peer.clone), name))
                before = repo.rev('HEAD')
                if before is None:                   # without it nobody could tell afterwards whether a commit was made
                    raise PigeonError('git could not say which commit this clone is at (`git -C %s rev-parse HEAD`). '
                                      'Nothing was sent.' % for_shell(peer.clone))
                keep_files = True
                # What the commit holds is looked at again once it exists: `git commit -- <paths>` takes the files from the
                # work tree a second time, and a hook or a filter of the clone can add a file, change a file or the
                # message, or make another commit. One that does not pass, or that could not be looked at (a read that
                # failed, an interrupt: it is not known to be good), is taken back.
                try:
                    repo.commit_paths('%s: %s' % (peer.me, letter_id), rel, peer.trailer)
                    why = made_commit_problem(cfg, peer, repo, before, rel, sources, root, allow_internal)
                except BaseException as ex:
                    commit_is_gone(ex)
                    raise
                if why:
                    hooks = ('See the hooks in %s/.git/hooks and `git -C %s config --get-regexp filter`.'
                             % (peer.clone, for_shell(peer.clone)))
                    refused = PigeonError('blocked: ' + why)
                    if commit_is_gone(refused, hooks):
                        raise PigeonError('blocked: %s The commit was taken back and nothing was sent. %s' % (why, hooks))
                    raise refused
            except BaseException:
                if not keep_files:
                    for p in created + ([Path(tmp_letter)] if tmp_letter else []):
                        try:
                            p.unlink()
                        except OSError:
                            pass
                    repo.run('reset', '-q', '--', *[str(p.relative_to(root)) for p in created], check=False) \
                        if created else None
                raise
            try:
                pushed = repo.push_with_retry(verify=lambda: push_gate(cfg, peer, repo, allow_internal))
            except PushBlocked as ex:
                raise PigeonError('%s\nThe letter %s is committed in %s and was NOT pushed.' % (ex, letter_id, peer.clone))
            if not pushed:
                raise PigeonError('the letter %s is committed but could not be pushed; when the network is back (or the disk '
                                 'has room again) run `pigeon push %s`%s' % (letter_id, peer.alias, push_problem_note(repo)), code=3)
        return letter_id, msg_path
    finally:
        shutil.rmtree(str(stage), ignore_errors=True)


def push_problem_note(repo: Repo) -> str:
    """The last thing git said when the pushes failed, for the end of a message (empty when there is nothing to say).
    The address in it is shown without credentials."""
    said = redact_text(repo.last_push_problem or '').strip()
    return '\n  git said: %s' % shown(said, 300) if said else ''


def fetch_problem_note(repo: Repo) -> str:
    """What git said when the last fetch failed, for the end of a message (empty when there is nothing to say)."""
    said = redact_text(repo.last_fetch_problem or '').strip()
    return '\n  git said: %s' % shown(said, 300) if said else ''


def push_pending(cfg: Config, peer: Peer, allow_internal: bool = False) -> int:
    """Push commits that were made but not pushed (a network failure during `send`). Returns how many were ahead.
    Only from the mailbox's branch, only after a successful fetch, only with a commit identity that is allowed (the
    rebase that goes before a push gives the commits the current identity as committer), and only commits that are
    letters of pigeon's own making and pass the outbound checks again: "nothing to push" is never said because
    something could not be found out."""
    repo = require_clone(peer)
    if repo.current_branch() != peer.branch:
        raise PigeonError('the clone is on branch %r, not %r; refusing to push from there'
                         % (repo.current_branch() or '(detached)', peer.branch))
    problem = push_address_problem(repo)
    if problem:
        raise PigeonError('blocked: ' + problem)
    with repo.lock():
        if not repo.fetch():
            raise PigeonError('git fetch failed in %s: cannot tell what is waiting to be pushed; check the network and '
                              '`pigeon doctor %s`%s' % (peer.clone, peer.alias, fetch_problem_note(repo)), code=3)
        ahead = repo.ahead_of_origin()
        if ahead is None:
            raise PigeonError('cannot compare this clone with %s (no such branch on the remote yet?); the first push of '
                              'a new mailbox is done by hand: git -C %s push -u origin %s'
                              % (repo.ref, for_shell(peer.clone), peer.branch))
        if ahead:
            problem = noreply_problem(peer, repo)
            if problem:
                raise PigeonError('blocked: ' + problem)
            problem = unpushed_problem(cfg, peer, repo, allow_internal)
            if problem:
                raise PigeonError('blocked: ' + problem)
            if not repo.push_with_retry(verify=lambda: push_gate(cfg, peer, repo, allow_internal)):
                raise PigeonError('push failed again; check `git -C %s status` and the network%s'
                                 % (for_shell(peer.clone), push_problem_note(repo)), code=3)
    return ahead
