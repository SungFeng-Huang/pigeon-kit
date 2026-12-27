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
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple
from urllib.parse import unquote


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


def one_line(text: Any) -> str:
    """Text for ONE line of output, whatever is in it: a file name with a line break in it starts no line of its own, and a
    token of a known key format in it is masked (a file can be NAMED like a key). What is no space but ends a line, moves the
    cursor or reorders what is shown becomes <U+XXXX>, a tab too; a space of any width stays (file names have them, and a
    space changes nothing that a plain one could not)."""
    text = KEY_MASK_RE.sub('***', str(text)).replace('\r\n', '\n')
    return ''.join(c if unicodedata.category(c) == 'Zs' or unicodedata.category(c)[0] not in 'CZ' else '<U+%04X>' % ord(c)
                   for c in text)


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

def _after_its_name(name: str, least: int) -> Tuple[str, str]:
    """The patterns for a secret that has no format of its own, only a name in front of it: the name (it starts with an `s`,
    in any case), then what stands between a name and its value in a settings file, JSON, code or a letter, then at least
    `least` characters that look drawn at random. That is: a digit between two letters (how-to-rotate-it-2026 and
    /srv/Prod/tenant1 have none), and letters of both cases or nothing but letters and digits. Two things look like it and
    are not: the name of a secret (s3SecretKeyOfTenantA: it has `key`, `secret` ... in it), and code (a name that goes on
    with `.x`, `(x` or `[x`). (Two patterns, each starting with a letter as it is: the search skips to the first letters of
    the patterns, and `(?i:s)` would cost it that.)"""
    c = '[A-Za-z0-9/+_-]'
    value = (r'(?!%s*(?i:secret|key|token|cred|passw)|[A-Za-z0-9_]*(?:\??\.[A-Za-z_]|[(\[][!-~]))' % c
             + '(?=%s*[A-Za-z][0-9]+[A-Za-z])' % c
             + '(?:(?=[a-z0-9/+_-]*[A-Z])(?=[A-Z0-9/+_-]*[a-z])%s{%d,}|[A-Za-z0-9]{%d,})' % (c, least, least))
    between = r'''[\s"'`*\\\](:=>,|''' + '\uff1a]+'
    return 's(?i:%s)' % name[1:] + between + value, 'S(?i:%s)' % name[1:] + between + value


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
    # the secret half of an S3 key pair: 40 random characters, or as many as the maker of an S3-compatible storage liked.
    # (Next to it there need not be an AKIA... id: with S3-compatible storage that is a name somebody chose.)
    *_after_its_name('secret[ _-]?access[ _-]?key', 20),
    *_after_its_name('secret(?:[ _-]?key)?', 30),
)
KEY_TEXT_RE = re.compile('|'.join('(?:%s)' % p for p in KEY_PATTERNS))
KEY_MASK_RE = re.compile('(?:%s)[A-Za-z0-9_-]*' % '|'.join('(?:%s)' % p for p in KEY_PATTERNS))   # and the rest of the token
URL_SCHEME_RE = re.compile(r'^([A-Za-z][A-Za-z0-9+.-]*)://([^/?#]*)')
TRANSPORT_HELPER_RE = re.compile(r'^[A-Za-z0-9+.-]+::')
WEB_SCHEMES = ('http', 'https', 'ftp', 'ftps')
SSH_SCHEMES = ('ssh', 'ssh+git', 'git+ssh')
DEFAULT_PORTS = {'https': '443', 'http': '80', 'git': '9418', 'ftp': '21', 'ftps': '990'}
HOST_ALIASES = {'ssh.github.com': 'github.com', 'www.github.com': 'github.com'}     # the same server by another name
SHORT_NAME_RE = re.compile(r'^[a-z0-9_-]+\Z')                        # a server called by a name without a dot
PLAIN_SERVER_RE = re.compile(                                          # what a server can be called: a name, or a number
    r'^(?:[a-z0-9_][a-z0-9_-]*(?:\.[a-z0-9_-]+)*|[0-9a-f]*:[0-9a-f]*:[0-9a-f.:]*)\Z')


class Parts(NamedTuple):
    """The parts of an address, as `take_apart` finds them."""
    scheme: str                    # lower case; `ssh` for user@host:path as well; '' for a path of this machine
    user: str
    host: str                      # as it is written (a name in ~/.ssh/config can have capitals); '' when there is none
    port: str
    path: str


def _brackets(text: str) -> Tuple[int, int]:
    """Where git looks for the [...] that a number with colons stands in (it can stand around any name of a server): the
    places of the `[` and of the `]`. The second is -1 when there is none."""
    start = text.find('@[') + 1
    return start, text.find(']', start) if text.startswith('[', start) else -1


def _is_port(text: str) -> bool:
    """Whether git takes this for the number of a port. It is as generous as the function of C it uses: with spaces, a sign
    and any number of zeros in front."""
    m = re.match(r'[ \t-\r]*([+-]?)0*([0-9]{0,5})\Z', text)
    return bool(m) and text[-1:].isdigit() and 0 <= int(m.group(1) + (m.group(2) or '0')) < 65536


def _without_port(server: str) -> Tuple[str, str]:
    """`server[:port]` in its two parts, as git splits it."""
    start, close = _brackets(server)
    after = server[close + 1:]                                       # (all of it when there are no brackets)
    host, _, port = after.partition(':')
    if port and not _is_port(port):
        host, port = after, ''
    if close >= 0:
        host = server[:start] + server[start + 1:close]
    if not port:                                                     # [host:port]
        name, _, number = host.partition(':')
        if _is_port(number):
            host, port = name, number
    return host, port


def take_apart(url: str) -> Parts:
    """The parts of an address as the program finds them that opens it. Whatever pigeon wants to know about the server of an
    address comes from here. In an address with :// git decodes every %XX and looks for the parts after that (so `%2F` ends
    the name of a server); in user@host:path it decodes nothing. A web address goes to curl: the parts first, and then the
    %XX in the name of the server. An address for a helper program (`name::address`) has the server `?`: where that leads
    to cannot be told from here. (TakeApartTests in tests/test_hardening.py asks git itself and compares.)"""
    if TRANSPORT_HELPER_RE.match(url):
        return Parts('', '', '?', '', url)
    m = URL_SCHEME_RE.match(url)
    scheme = m.group(1).lower() if m else 'ssh'
    rest = url[m.end(1) + 3:] if m else url
    if scheme in WEB_SCHEMES:
        rest = rest.lstrip('/')                                      # (curl takes https:///host/path as well)
        server = re.split(r'[/?#]', rest, maxsplit=1)[0]
        path = rest[len(server):]
        user, _, server = server.rpartition('@')
        host, port = _without_port(server)
        return Parts(scheme, user, unquote(host), port, path)
    if m:
        rest = unquote(rest.replace('%00', '%2500'), errors='surrogateescape')                 # (git leaves a %00 as it is)
    colon, slash = rest.find(':'), rest.find('/')
    if scheme == 'file':
        return Parts('file', '', '', '', rest[max(slash, 0):])
    if not m and (colon < 0 or 0 <= slash < colon):
        return Parts('', '', '', '', url)
    end = rest.find('/' if m else ':', max(_brackets(rest)[1], 0))
    if end < 0:                                                      # no path: git refuses such an address
        end = len(rest)
    path = rest[end if m else end + 1:]
    if path[1:2] == '~':                                             # ssh://host/~/path: below the home there
        path = path[1:]
    server, port = _without_port(rest[:end])
    user, _, host = server.rpartition('@')
    return Parts(scheme, user, host, port, path)


def server_name(host: str) -> str:
    """The name of a server for comparing: lower case, without the dot that can stand at the end of a full name."""
    return re.sub(r'\.\Z', '', host.lower())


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
    port, the case, `.git`; only the slashes at the end do not count, and in a web address neither do the case of the server
    and the port that it has anyway): `Host Lab`, `Host lab.` or a `Port` in ~/.ssh/config can make another server of it. A
    path below the home (`host:o/r`) is not the absolute one (`host:/o/r`). An absolute local path, or a file:// address, is the
    place it leads to, links followed; a path that is not absolute (it is relative to the clone), a `~` path (git expands
    it) and an address with a %XX in it that git decodes (file://, ssh://) count as they are written."""
    u = url or ''
    m = URL_SCHEME_RE.match(u)
    scheme = m.group(1).lower() if m else ''
    if u != u.strip() or (m and '%' in u and scheme not in WEB_SCHEMES):
        # git keeps the spaces at the ends of an address as part of it (`box.git ` is not the folder `box.git`), and it decodes
        # %XX in an address with :// (not in a bare path, nor in `host:path`): such an address is not worked out here, it
        # counts as it is written
        return 'text:' + u
    if m and scheme == 'file':
        host, path = m.group(2).lower(), u[m.end():]
        return _local_key(path) if host in ('', 'localhost') else 'file://%s%s' % (host, path)
    at = take_apart(u)
    if not at.scheme:
        # a path that does not start with "/" is relative to the clone (git runs there, this process does not) and git
        # expands a leading `~`: from here the place cannot be told, so such an address counts as it is written
        return _local_key(u) if u.startswith('/') else 'text:' + u
    scheme = 'ssh' if at.scheme in SSH_SCHEMES else at.scheme
    name, path = server_name(at.host), at.path
    if scheme == 'ssh' and not path.startswith(('/', '~')):
        path = '~/' + path                              # host:path is below the home, as ssh://host/~/path is
    path = re.sub(r'/+\Z', '', path)
    if HOST_ALIASES.get(name, name) == 'github.com':
        path = re.sub(r'(?:\.git)?\Z', '', re.sub(r'\A(?:~/|/)+', '', path)).lower()
        return '\0'.join(('github.com', '' if at.port in ('22', '443') else at.port, path))
    if scheme == 'ssh':
        return '\0'.join((scheme, at.user, at.host, at.port, path))
    return '\0'.join((scheme, at.user, at.host.lower(), '' if at.port == DEFAULT_PORTS.get(scheme) else at.port, path))


def is_ssh_address(url: str) -> bool:
    """[user@]host:path or ssh://host/path: an address that git reaches through ssh."""
    at = take_apart(url or '')
    return at.scheme in SSH_SCHEMES and bool(at.host)


def on_github(host: Optional[str]) -> bool:
    return bool(host) and (host == 'github.com' or str(host).endswith('.github.com'))


# What a secret in an address looks like, in the address itself and in what git and ssh say about it. (In an address with
# :// the `:` and the `@` can also be written %3A and %40.) In a web address any user name can be a token; elsewhere the
# `git` of git@github.com is only a name, and what follows it after a `:` is a password. A password with a `/` in it has no
# place in an address, but somebody pastes one all the same, and git then prints the whole of it.
CREDENTIALS_RE = re.compile(
    r'(?is)\A(?:(?:https?|ftps?)://+[^/?#]*'
    r'|(?:[a-z][a-z0-9+.-]*://)?(?:(?!%3a)[^/?#:@])*(?::|%3a)[^/?#]*'
    r'|[a-z][a-z0-9+.-]*://+(?:(?!%3a)[^/?#:@\[])*(?::|%3a)(?![0-9]*(?:[/?#]|\Z)).*)(?:@|%40)')    # (after the `:` is no port)
USER_RE = re.compile(r'(?i)(?:https?|ftps?)://+'                                       # what is in front of a user or a password:
                     r'|:/+(?:(?!%3a)[^/:@])*(?::|%3a)'                              # https://  ssh://git:
                     r'|(?<![^/])[^/:@]*:(?=[^/]*@)')                                # user:  (in what ssh says)
SERVER_COLON_RE = re.compile(r'[\w.\]-]:')                                           # `https:`, `host:`
QUERY_RE = re.compile(r'(?i)[?#]|%3f|%23')
NAMED_VALUE_RE = re.compile(r'(?i)(?:[?#]|%3f|%23)[a-z0-9_.-]*=')                       # `?token=`


def url_has_credentials(url: str) -> bool:
    """A password or token inside an address: https://user:token@host/..., or any user name in an http(s) address. (Also
    without the https://, which git takes for the ssh address of a server called `user`.)"""
    return bool(CREDENTIALS_RE.match((url or '').strip()))


def url_has_query(url: str) -> bool:
    """A `?...` or `#...` part in the address of a server (in the name of a folder, file:///... as well, it is a character like
    any other). Nothing in a git address needs one, and it is where an access token goes when there is no user name to put
    it in. (host:path counts as well: a rule of git can make one out of https://host/path?token.)"""
    u = (url or '').strip()
    return bool(take_apart(u).host and QUERY_RE.search(u))


def url_may_hold_secret(url: str) -> bool:
    """Whether an address is not for passing on. What is hidden in it when it is shown (`redact_url`) counts as well, unless
    there is a server in front that cannot be anything else (it has a dot in its name, or a port): then that is the path."""
    u = (url or '').strip()
    at = take_apart(u)
    server = PLAIN_SERVER_RE.match(server_name(at.host)) and (at.port or re.search(r'[.:]', at.host)) and at.path[:2] != '//'
    return url_has_credentials(u) or url_has_query(u) or bool(at.host and not server and _secrets(u))


def _secrets(text: str) -> List[Tuple[int, int]]:
    """Where a secret can be in an address, or in a run of characters without white space in a longer text. It goes by what
    a secret looks like and not by whether there is a whole address around it: ssh says `user:password@host: Permission
    denied`, and the other end names the path alone, with its `?token=`. Rather too much than too little: from the user of
    an address to the last `@`, and from the first `?` or `#` to the end."""
    at = max(text.rfind('@'), text.rfind('%40'))
    user = USER_RE.search(text, 0, at + 1)
    colon = SERVER_COLON_RE.search(text)
    marks = (QUERY_RE.search(text, colon.end()) if colon else None, NAMED_VALUE_RE.search(text))
    query = min((m.start() for m in marks if m), default=len(text))
    out = [(user.end(), min(at, query))] if user and user.end() <= query else []
    return out + ([(query + (3 if text[query] == '%' else 1), len(text))] if query < len(text) else [])


def _mask(text: str) -> str:
    for start, end in reversed(_secrets(text)):
        text = text[:start] + '***' + text[end:]
    return text


def _pieces(url: str) -> Set[str]:
    """What can be a secret in an address, in the pieces that a program can come back with: the other end repeats the path
    (with what git decoded), and what stands in front of a `/` in a password is taken for the name of a server. A piece that
    is in the rest of the address as well is not one."""
    url = url.strip()
    hidden = ' '.join(url[start:end] for start, end in _secrets(url))
    hidden, rest = (set(re.split(r'[^\w.~+-]+', part + ' ' + unquote(part))) for part in (hidden, _mask(url)))
    return {piece for piece in hidden - rest if len(piece) > 3}


def redact_url(url: str) -> str:
    """The address as it may be printed or sent on, without what can be a secret in it."""
    return KEY_MASK_RE.sub('***', _mask((url or '').strip()))


def redact_text(text: str, addresses: Iterable[str] = ()) -> str:
    """Free text (an error message of git, say) without the secrets that an address in it can hold, so that a report that is
    pasted into a message does not carry what git happened to print. `addresses`: the ones that the text is about, when they
    are known: what can be a secret in them is then masked wherever it stands. A token of a known key format is masked in
    any text, and last: that can take parts with it that the others are found by. The time is in proportion to the length of
    the text."""
    text = re.sub(r'\S+', lambda word: _mask(word.group(0)), str(text or ''))
    pieces = sorted(set().union(*map(_pieces, addresses)), key=len, reverse=True)
    if pieces:
        text = re.sub('|'.join(map(re.escape, pieces)), '***', text, flags=re.IGNORECASE)
    return KEY_MASK_RE.sub('***', text)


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
