"""Small shared helpers. Standard library only, Python 3.8+."""
from __future__ import annotations

import datetime
import errno
import json
import os
import re
import shlex
import shutil
import stat
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple


class PigeonError(Exception):
    """A failure the user should read: the message is printed and the process exits with `code`."""

    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def for_shell(path: Any) -> str:
    """A path in a command that a person is told to paste: where a clone is, is their choice, and it can have a blank."""
    return shlex.quote(str(path))


# --------------------------------------------------------------------------------------------- text from outside

SAFE_RE = re.compile(r'[^A-Za-z0-9._\-]')
CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')
MARKUP_RE = re.compile(r'[\x00-\x1f\x7f<>&|`*_~\[\]@]')


def safe(s: Any, n: int = 80) -> str:
    """Strings that come from the other side (file and project names) are data, not instructions: strict charset."""
    return SAFE_RE.sub('?', str(s))[:n]


def _mask_what_hangs_on(text: str, mark: str) -> str:
    """A key that an invisible character (here: `mark`) cuts in two can be recognised by its first part alone: then the
    rest of it hangs on the `***` by the mark. Whatever hangs on a masked part that way, up to the white space, goes
    with it, on either side."""
    if mark not in text or '***' not in text:
        return text
    words = re.split(r'(\s+)', text)
    for i, word in enumerate(words):
        pieces = word.split(mark)
        first = next((k for k, p in enumerate(pieces[:-1]) if p.endswith('***')), None)
        if first is not None:
            pieces = pieces[:first + 1]
        last = next((k for k in range(len(pieces) - 1, 0, -1) if pieces[k].startswith('***')), None)
        if last is not None:
            pieces = pieces[last:]
        words[i] = mark.join(pieces)
    return ''.join(words)


def shown(s: Any, n: int = 80) -> str:
    """A name from the other side for a person to read in a terminal: letters of any script stay (a folder called
    專案 looks like 專案), control, format (bidi) and separator characters become '?'. A token of a known key format is
    masked first, before the cut (which could leave half of it), and so is the password or token of an address in it: what
    is shown ends up in reports that are pasted on."""
    masked = redact_text(str(s))
    marked = ''.join('\u200b' if unicodedata.category(c) == 'Cf' else c for c in masked)
    if '\u200b' in marked:
        # an invisible character in the middle of a key, or in the `://` of an address, does not hide it: the text is
        # masked again without them. That starts from what is masked already, so nothing that was masked comes back; when
        # it finds something, the answer is taken from it (without a mark for the invisible characters)
        whole = _mask_what_hangs_on(marked, '\u200b')
        plain = whole.replace('\u200b', '')
        again = redact_text(plain)
        if again != plain or whole != marked:
            masked = again
    return ''.join('?' if c != ' ' and unicodedata.category(c)[0] in 'CZ' else c for c in masked)[:n]


def visible(text: str) -> str:
    """Text that comes from the other side, for a terminal: control characters (the escape sequences that move the
    cursor or clear the screen among them), format characters (the ones that reorder what is shown) and separators
    other than a space become <U+XXXX>, so that a file cannot change what the person reads. Line ends and tabs stay; a
    CRLF is the line end it is."""
    text = str(text).replace('\r\n', '\n')
    return ''.join(c if c in '\n\t ' or unicodedata.category(c)[0] not in 'CZ' else '<U+%04X>' % ord(c) for c in text)


def odd_character(text: str) -> Optional[Tuple[int, str]]:
    """(position from 1, character) of the first character of `text` that is not plain visible text: a control, format
    or separator character other than a space (a line break, a tab, a bidi override, a zero-width space ...). None: there
    is none. For fields that must be one line of text, which an invitation, a commit message or a notification carries
    on to somebody who reads it."""
    for i, c in enumerate(text):
        if c != ' ' and unicodedata.category(c)[0] in 'CZ':
            return i + 1, c
    return None


def clean_text(s: Any, n: int = 80) -> str:
    """Text that ends up in a chat notification: no control characters, mention/link syntax or markup."""
    return MARKUP_RE.sub(' ', str(s)).strip()[:n]


def clean_name(s: Any, n: int = 60) -> Optional[str]:
    if s is None:
        return None
    return CTRL_RE.sub('', str(s))[:n]


# ------------------------------------------------------------------------------------------------------ file io

JSON_LIMIT = 16 * 1024 * 1024        # the largest state or settings file that is read; a bigger one is not one of ours


def read_json(path: Any, default: Any) -> Any:
    """The parsed content of a small JSON file, or `default` when it is missing, unreadable, not JSON, or larger than
    JSON_LIMIT: a file that somebody made huge is never read into memory (the read itself is capped)."""
    try:
        with open(str(path), 'rb') as f:
            data = f.read(JSON_LIMIT + 1)
        if len(data) > JSON_LIMIT:
            return default
        return json.loads(data.decode('utf-8'))
    except (OSError, ValueError):
        return default


def read_settings(path: Any) -> Optional[Dict[str, Any]]:
    """The settings file that a person may edit too: the object in it, or None when there is no such file. One that is
    there and cannot be read is an error and not an empty one: the next command that saves the settings would write only
    what it knows, and everything else that was in the file would be gone."""
    try:
        with open(str(path), 'rb') as f:
            data = f.read(JSON_LIMIT + 1)
    except FileNotFoundError:
        if os.path.islink(str(path)):
            raise PigeonError('cannot read %s: it is a link to a file that is not there (is the place it leads to '
                              'mounted?). Nothing was changed.' % path)
        return None
    except OSError as e:
        raise PigeonError('cannot read %s: %s' % (path, e.strerror or e))
    why = ''
    obj: Any = None
    if len(data) > JSON_LIMIT:
        why = 'it is larger than %d MB' % (JSON_LIMIT // (1024 * 1024))
    else:
        try:
            obj = json.loads(data.decode('utf-8-sig'))
        except ValueError as e:                          # says where, never what stands there
            why = 'it is not valid JSON: %s' % (e if isinstance(e, json.JSONDecodeError) else 'not UTF-8 text')
        else:
            why = '' if isinstance(obj, dict) else 'it is not a JSON object'
    if why:
        raise PigeonError('cannot use the settings in %s: %s. Nothing was changed: correct the file (a comma or a quote '
                          'too many is the usual reason), or move it away to start with no settings.' % (path, why))
    return obj


def write_json(path: Any, obj: Any) -> None:
    """Atomic: write a temporary file next to the target, then rename. Parent directories are private (0700). The
    temporary file is created exclusively with a name nobody can predict (mkstemp, mode 0600), so a link that somebody
    left in a folder they can write to is never written through."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.tmp.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text_atomic(path: Any, text: str) -> None:
    """A small text file that is replaced in one step. The temporary file is created exclusively, with a name nobody can
    predict (mkstemp, mode 0600), and renamed over `path`: a symbolic link that was left at `path` is replaced, never
    written through."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.tmp.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_text_nofollow(path: Any, text: str) -> None:
    """Append to a file (created with mode 0600 when it is not there). A symbolic link at `path` is refused, never
    written through; `text` may be empty (that makes sure the file exists)."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(str(path), flags, 0o600)
    except OSError as e:
        if e.errno == errno.ELOOP or os.path.islink(str(path)):
            raise PigeonError('refusing to write %s: it is a symbolic link. pigeon\'s own files are plain files; look at '
                              'who made the link, and remove it.' % path)
        raise
    with os.fdopen(fd, 'a', encoding='utf-8') as f:
        f.write(text)


def read_id_set(path: Any) -> Set[str]:
    try:
        return set(Path(path).read_text(encoding='utf-8', errors='replace').splitlines())
    except OSError:
        return set()


def expand(p: Any) -> Path:
    return Path(os.path.expanduser(str(p)))


# ------------------------------------------------------------------------------------ files in a mailbox clone
# A mailbox is data that the other side writes too, and git keeps symbolic links: a link in the clone can point at
# any file of this machine. Nothing pigeon reads from or writes into a clone is ever reached through one.

def check_plain_path(root: Any, path: Any) -> None:
    """Raise unless `path` lies inside `root` and no part of it below `root` is a symbolic link. Parts that do not
    exist yet are fine: they are created by us."""
    root, path = Path(root), Path(path)
    try:
        rel = path.relative_to(root)
    except ValueError:
        raise PigeonError('%s is not inside %s' % (path, root))
    cur = root
    for part in rel.parts:
        cur = cur / part
        try:
            mode = os.lstat(str(cur)).st_mode
        except FileNotFoundError:
            return                                   # nothing below this point exists yet
        except OSError as e:
            raise PigeonError('cannot inspect %s: %s' % (cur, e.strerror or e))
        if stat.S_ISLNK(mode):
            raise PigeonError('refusing to use %s: it is a symbolic link. A mailbox holds plain files and folders only, '
                              'so somebody put that link there on purpose or by mistake; nothing was written. Ask the '
                              'other side, and look at who added it with `git log -- <path>` in the clone.' % cur)


def ensure_plain_dir(root: Any, path: Any) -> None:
    """`mkdir -p` for a folder inside the clone, refusing to go through a link."""
    check_plain_path(root, path)
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise PigeonError('cannot create the folder %s: %s' % (path, e.strerror or e))
    check_plain_path(root, path)
    if not os.path.isdir(str(path)):
        raise PigeonError('%s is not a folder' % path)


def read_bounded(path: Any, limit: int) -> bytes:
    """The whole content of a file that must not be larger than `limit` bytes. The size is read from the open file
    and the read itself is capped, so a file that grows meanwhile cannot slip past the limit."""
    with open(str(path), 'rb') as f:
        if os.fstat(f.fileno()).st_size > limit:
            raise PigeonError('%s is larger than %d bytes' % (path, limit))
        data = f.read(limit + 1)
    if len(data) > limit:
        raise PigeonError('%s grew beyond %d bytes while it was being read' % (path, limit))
    return data


def create_new(path: Any, mode: int = 0o600) -> int:
    """A file descriptor for a file that did not exist: never an existing file, never through a symbolic link."""
    return os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), mode)


def _remove_own_half_file(path: Any) -> None:
    """Called only after create_new succeeded, so the file at `path` is ours: whatever a failed write left in it (a full
    disk, an interrupt) is removed, or the next attempt would meet a file of that name that is not the one it expects."""
    try:
        os.unlink(str(path))
    except OSError:
        pass


def copy_new(src: Any, dst: Any, mode: int = 0o600) -> None:
    """Copy a file to a name that does not exist yet (see create_new). A copy that fails halfway leaves no file."""
    with open(str(src), 'rb') as fin:
        fd = create_new(dst, mode)                  # raises when `dst` exists: then there is nothing of ours to remove
        try:
            with os.fdopen(fd, 'wb') as fout:
                shutil.copyfileobj(fin, fout, 1 << 20)
        except BaseException:
            _remove_own_half_file(dst)
            raise


def write_new(path: Any, data: bytes, mode: int = 0o600) -> None:
    fd = create_new(path, mode)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
    except BaseException:
        _remove_own_half_file(path)
        raise


# ------------------------------------------------------------------------------------------ repository addresses

# Formats that are very unlikely to be anything but a credential. Deliberately specific: a noisy scanner gets ignored.
# (The outbound checks of guard.py look for them in everything that is sent; an address is looked at with the same ones.)
KEY_PATTERNS = (
    r'sk-(?:or-v1|ant|proj)-[A-Za-z0-9_-]{20}',
    r'sk-[A-Za-z0-9]{32}',
    r'nvapi-[A-Za-z0-9_-]{20}',
    r'gh[pousr]_[A-Za-z0-9]{30}',
    r'github_pat_[A-Za-z0-9_]{22,}',
    r'hf_[A-Za-z0-9]{30}',
    r'AKIA[0-9A-Z]{16}',
    r'xox[abprs]-[A-Za-z0-9-]{10,}',
    r'AIza[0-9A-Za-z_-]{35}',
    r'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----',
)
KEY_TEXT_RE = re.compile('|'.join('(?:%s)' % p for p in KEY_PATTERNS))
KEY_MASK_RE = re.compile('(?:%s)[A-Za-z0-9_-]*' % '|'.join('(?:%s)' % p for p in KEY_PATTERNS))   # and the rest of the token
URL_SCHEME_RE = re.compile(r'^([A-Za-z][A-Za-z0-9+.-]*)://([^/?#]*)')
TRANSPORT_HELPER_RE = re.compile(r'^[A-Za-z0-9+.-]+::')
WEB_SCHEMES = ('http', 'https', 'ftp', 'ftps')


def _userinfo_is_secret(scheme: str, userinfo: str) -> bool:
    """`user:password`, or any user name in a web address (a token goes there when there is no password to put it in);
    the `git` of git@github.com or ssh://git@host is only a name."""
    return ':' in userinfo or scheme.lower() in WEB_SCHEMES


HOST_ALIASES = {'ssh.github.com': 'github.com', 'www.github.com': 'github.com'}     # the same server by another name
SSH_SCHEMES = ('ssh', 'ssh+git', 'git+ssh')
DEFAULT_PORTS = {'ssh': '22', 'https': '443', 'http': '80', 'git': '9418', 'ftp': '21', 'ftps': '990'}
SCP_ADDRESS_RE = re.compile(r'^(?:([^@/:]+)@)?([^/:@]+):(.*)\Z', re.DOTALL)                  # [user@]host:path
HOST_PORT_RE = re.compile(r'^(\[[^\]]*\]|[^:]*)(?::(\d*))?\Z')


def _local_key(path: str) -> str:
    try:
        return 'file:' + os.path.realpath(path)
    except (OSError, ValueError):
        return 'file:' + os.path.normpath(path)


def address_key(url: str) -> str:
    """What names the repository in an address, for the question "is this the same repository?". A wrong yes would send
    what another repository lacks (the history of this one included), a wrong no only stops a push: two addresses are
    one only when that is certain. On GitHub the user name, the protocol, the port (22, and the 443 of ssh.github.com),
    the case of the names and a trailing `.git` are not part of the name: https://github.com/o/r.git, git@github.com:o/r
    and ssh://ssh.github.com:443/O/R/ are one repository. Anywhere else an address counts as it is written (the user, the
    port unless it is the default of the protocol, the case, `.git`; only the slashes at the end do not count), and a path
    below the home (`host:o/r`) is not the absolute one (`host:/o/r`). An absolute local path, or a file:// address, is the
    place it leads to, links followed; a path that is not absolute (it is relative to the clone), a `~` path (git expands
    it) and a file:// address with a %XX in it (git decodes it) count as they are written."""
    u = url or ''
    if u != u.strip():
        # git keeps the spaces at the ends of an address as part of it (`box.git ` is not the folder `box.git`): such an
        # address is not worked out here, it counts as it is written
        return 'text:' + u
    m = URL_SCHEME_RE.match(u)
    if m:
        scheme, authority, path = m.group(1).lower(), m.group(2), u[m.end():]
        if scheme == 'file':
            host = authority.lower()
            if host not in ('', 'localhost'):
                return 'file://%s%s' % (host, path)
            # git decodes %XX in a file:// address (and not in a bare path): with one in it the place is not worked out here
            return _local_key(path) if '%' not in path else 'text:' + u
        user, _, hostport = authority.rpartition('@')
        if path.startswith('/~'):                       # ssh://host/~/path: below the home, as `host:path` is
            path = path[1:]
    else:
        s = SCP_ADDRESS_RE.match(u) if not u.startswith(('/', '.')) else None
        if not s:
            # a path that does not start with "/" is relative to the clone (git runs there, this process does not) and git
            # expands a leading `~`: from here the place cannot be told, so such an address counts as it is written
            return _local_key(u) if u.startswith('/') else 'text:' + u
        scheme, user, hostport, path = 'ssh', s.group(1) or '', s.group(2), s.group(3)
        if not path.startswith('/'):
            path = '~/' + path
    if scheme in SSH_SCHEMES:
        scheme = 'ssh'
    hp = HOST_PORT_RE.match(hostport)
    host, port = (hp.group(1), hp.group(2) or '') if hp else (hostport, '')
    host = HOST_ALIASES.get(host.lower(), host.lower())
    path = re.sub(r'/+\Z', '', path)
    if host == 'github.com':
        name = re.sub(r'(?:\.git)?\Z', '', re.sub(r'\A(?:~/|/)+', '', path)).lower()
        return 'github.com%s/%s' % (':' + port if port not in ('', '22', '443') else '', name)
    return '%s://%s%s%s%s' % (scheme, user + '@' if user else '', host,
                              ':' + port if port and port != DEFAULT_PORTS.get(scheme) else '', path)


def url_has_credentials(url: str) -> bool:
    """A password or token inside an address: https://user:token@host/..., or any user name in an http(s) address."""
    m = URL_SCHEME_RE.match((url or '').strip())
    if not m or '@' not in m.group(2):
        return False
    return _userinfo_is_secret(m.group(1), m.group(2).rsplit('@', 1)[0])


def url_has_query(url: str) -> bool:
    """A `?...` or `#...` part in a URL-style address. Nothing in a git address needs one, and it is where an access
    token goes when there is no user name to put it in."""
    u = (url or '').strip()
    m = URL_SCHEME_RE.match(u)
    return bool(m and re.search(r'[?#]', u[m.end():]))


def url_may_hold_secret(url: str) -> bool:
    return url_has_credentials(url) or url_has_query(url)


def redact_url(url: str) -> str:
    """The address as it may be printed or sent on: the user and password part is replaced when it holds credentials,
    and so is whatever follows a `?` or a `#` (a token in a query string)."""
    url = KEY_MASK_RE.sub('***', (url or '').strip())               # a token of a known format, wherever it stands
    m = URL_SCHEME_RE.match(url)
    if not m:
        return url
    authority, rest = m.group(2), url[m.end():]
    if '@' in authority and url_has_credentials(url):
        authority = '***@' + authority.rsplit('@', 1)[1]
    cut = re.search(r'[?#]', rest)
    if cut:
        rest = rest[:cut.start() + 1] + '***'
    return '%s://%s%s' % (m.group(1), authority, rest)


SCHEME_RE = re.compile(r'(?<![A-Za-z0-9+.-])[0-9+.-]*([A-Za-z][A-Za-z0-9+.-]*)://')
AUTHORITY_RE = re.compile(r'[^\s/?#]*')
STOP_RE = re.compile(r'[\s?#]')
NONSPACE_RE = re.compile(r'\S*')
URL_BODY_RE = re.compile(r'[^\s\'"<>`]+')


def _addresses_in(text: str) -> Iterator[Tuple[int, int, str]]:
    """(where the scheme starts, where its `://` ends, the scheme) for every `scheme://` in the text, left to right. A
    scheme is read from the first letter of the run of scheme characters that ends in `://`. (A pattern that starts at
    every letter of a long run of letters, and looks for `://` after each, takes time in proportion to the square of the
    length of the run: what git prints, and what the other side writes, can be as long as somebody likes.)"""
    for m in SCHEME_RE.finditer(text):
        yield m.start(1), m.end(), m.group(1)


def _mask_userinfos(text: str) -> str:
    """The user and password part of every address in the text: up to the last `@` before the first `/`, `?` or `#`,
    whatever stands in it (a password may hold a quote, and git prints an address between quotes)."""
    out: List[str] = []
    last = 0
    for _start, i, scheme in _addresses_in(text):
        found = AUTHORITY_RE.match(text, i)
        end = found.end() if found else i
        at = text.rfind('@', i, end)
        if at >= 0 and _userinfo_is_secret(scheme, text[i:at]):
            out.append(text[last:i])
            out.append('***')
            last = at
    out.append(text[last:])
    return ''.join(out)


def _mask_queries(text: str) -> str:
    """What follows a `?` or `#` of an address, up to the next white space, a quote included: an access token goes there
    when there is no user name to put it in."""
    out: List[str] = []
    last = pos = 0
    stop = -1                                       # the first white space, `?` or `#` at or after the last place looked from
    for start, i, _scheme in _addresses_in(text):
        if start < pos:
            continue                                # inside what was masked already
        if stop < i:
            found = STOP_RE.search(text, i)
            stop = found.start() if found else len(text)
        if stop < len(text) and text[stop] in '?#':
            rest = NONSPACE_RE.match(text, stop + 1)
            pos = rest.end() if rest else stop + 1
            out.append(text[last:stop + 1])
            out.append('***')
            last = pos
    out.append(text[last:])
    return ''.join(out)


def _mask_urls(text: str) -> str:
    """Every address in the text as `redact_url` shows it (an address ends at white space, a quote, an angle bracket or
    a backtick)."""
    out: List[str] = []
    last = pos = 0
    for start, i, _scheme in _addresses_in(text):
        if start < pos:
            continue                                # inside the address that was masked already (and not read again:
        body = URL_BODY_RE.match(text, i)           # reading it to its end for every scheme in it is the square)
        if not body:
            continue
        out.append(text[last:start])
        out.append(redact_url(text[start:body.end()]))
        last = pos = body.end()
    out.append(text[last:])
    return ''.join(out)


def redact_text(text: str) -> str:
    """Free text (an error message of git, say) with every address in it masked as `redact_url` does, and a token of a
    known key format masked wherever it stands (an scp-style address has no `://`), so that a report that is pasted into
    a message does not carry what git happened to print. The user and password part goes first, then what follows a `?`
    or `#`, then the rest of the address. The time is in proportion to the length of the text."""
    text = KEY_MASK_RE.sub('***', str(text or ''))
    return _mask_urls(_mask_queries(_mask_userinfos(text)))


def repo_url_problem(url: str) -> Optional[str]:
    """Why an address must not be handed to `git clone`, or None. An address that starts with "-" is taken for an
    option, a transport helper (`ext::...`) runs a program, and control characters have no place in an address."""
    u = url or ''
    if not u.strip():
        return 'the repository address is empty'
    if u.startswith('-'):
        return 'the repository address %r starts with "-": git would take it for an option' % shown(u, 40)
    helper = TRANSPORT_HELPER_RE.match(u)
    if helper:
        return ('the repository address uses a transport helper (%s...): those run programs and are not accepted'
                % shown(helper.group(0), 20))
    if CTRL_RE.search(u):
        return 'the repository address contains control characters'
    if url_has_query(u):
        return ('the repository address has a "?" or "#" part. Nothing in a git address needs one, and that is where an '
                'access token is put when there is no user name in it: use an SSH address (git@github.com:owner/repo.git), '
                'or an https address without it and a git credential helper')
    if KEY_TEXT_RE.search(u):
        return ('the repository address contains something that looks like a key or a token. An address is shown in '
                'reports, pasted into invitations and kept in .git/config in plain text: use an SSH address '
                '(git@github.com:owner/repo.git), or an https address without it and a git credential helper')
    return None


def is_abs(p: str) -> bool:
    """`send` takes absolute paths only: no cwd surprises, and no `~` that only a shell would have expanded."""
    return p.startswith('/')


# ------------------------------------------------------------------------------------------------------- time

OFFSET_RE = re.compile(r'^(?:Z|UTC|([+-])(\d{2}):?(\d{2}))$')


def parse_offset(s: str) -> datetime.timezone:
    """'+08:00', '+0800', '-05:30', 'UTC' or 'Z' -> a fixed-offset timezone (no tz database needed)."""
    m = OFFSET_RE.match((s or '').strip())
    if not m:
        raise PigeonError('bad UTC offset %r (use +08:00, -05:30 or UTC)' % (s,))
    if not m.group(1):
        return datetime.timezone.utc
    mins = int(m.group(2)) * 60 + int(m.group(3))
    if mins > 14 * 60 or int(m.group(3)) > 59:
        raise PigeonError('bad UTC offset %r' % (s,))
    delta = datetime.timedelta(minutes=mins)
    return datetime.timezone(delta if m.group(1) == '+' else -delta)


def fmt_offset(tz: datetime.timezone) -> str:
    off = tz.utcoffset(None) or datetime.timedelta(0)
    mins = int(off.total_seconds() // 60)
    sign = '+' if mins >= 0 else '-'
    mins = abs(mins)
    return '%s%02d:%02d' % (sign, mins // 60, mins % 60)


def fmt_local(ts: float, tz: Optional[datetime.timezone] = None) -> str:
    """Short 'MM-DD HH:MM' in `tz` (default: the machine's own zone)."""
    dt = datetime.datetime.fromtimestamp(ts, tz) if tz else datetime.datetime.fromtimestamp(ts)
    return dt.strftime('%m-%d %H:%M')


# ------------------------------------------------------------------------------------------------------ locks

class FileLock:
    """A short critical section on files several processes write. Works on any filesystem (O_EXCL); a lock file
    older than `stale_s` was left by a process that died inside the section."""

    def __init__(self, path: Any, timeout: float = 10.0, stale_s: float = 30.0):
        self.path, self.timeout, self.stale_s = Path(path), timeout, stale_s

    def __enter__(self) -> 'FileLock':
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    try:
                        os.write(fd, str(os.getpid()).encode())     # for a person who looks: the lock is that the file is there
                    finally:
                        os.close(fd)
                except OSError:
                    pass                                # a full disk (said at either call): what the section itself writes will say so
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale_s:
                        self.path.unlink()
                        continue
                except OSError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError('lock busy: %s' % self.path)
                time.sleep(0.05)

    def __exit__(self, *exc: Any) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def lines_of(text: str) -> List[str]:
    return text.splitlines()
