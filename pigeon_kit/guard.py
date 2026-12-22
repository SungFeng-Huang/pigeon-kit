"""Outbound checks: nothing leaves this machine through `pigeon send` without passing them.

What is checked (all before anything is written to the repository):
  * file names that look like key material (.env, *.pem, id_rsa*, id_ed25519*), also inside tar / zip archives;
  * well-known secret formats (API keys, tokens, private keys) in the body, in attachments and inside archives;
  * the user's own deny list (regular expressions, one per line: internal host names, internal domains, account
    names, paths ...), case-insensitive the way Python's `re.IGNORECASE` is: letters that have one upper- and one
    lower-case form match each other in any script (`É` and `é`), a letter whose case change is a different number of
    letters does not (`ß` is not `SS`: a list that must catch both spells both);
  * the size of every file;
  * the summary line of the letter.

What is checked is what is sent: `pigeon send` copies each file once into a private folder, checks that copy and sends
that copy (see mail.send_letter), so a file that changes between the check and the send cannot slip through.

The checks reduce accidents; they cannot recognise every secret or every company-internal fact. The human
decides what gets sent; see SECURITY.md.
"""
from __future__ import annotations

import os
import re
import tarfile
import zipfile
from pathlib import Path
from typing import Any, List, NamedTuple, Optional, Pattern, Tuple

from .letters import SUMMARY_MAX, SUMMARY_RE
from .util import KEY_PATTERNS, PigeonError

# The formats that are very unlikely to be anything but a credential: KEY_PATTERNS, kept in util.py (an address is looked
# at with the same ones).
KEY_RE = re.compile('|'.join('(?:%s)' % p for p in KEY_PATTERNS).encode())
KEYFILE_NAME_RE = re.compile(r'^(?:\.env.*|.*\.pem|id_rsa.*|id_ed25519.*|id_ecdsa.*|.*\.p12|.*\.pfx)$',
                             re.IGNORECASE)   # not case sensitive: ID_RSA and cert.PEM are key files too


def human_size(n: int) -> str:
    """Decimal units, like the limit itself (`max_bytes` is in bytes; 50 MB = 50,000,000 bytes)."""
    if n >= 1_000_000:
        return '%s MB' % ('%.1f' % (n / 1e6)).rstrip('0').rstrip('.')
    if n >= 1_000:
        return '%s KB' % ('%.1f' % (n / 1e3)).rstrip('0').rstrip('.')
    return '%d bytes' % n


def size_pair(n: int, limit: int) -> Tuple[str, str]:
    """The size and the limit as words; when rounding would make them look equal ("50 MB is over the 50 MB
    limit"), the exact byte counts."""
    a, b = human_size(n), human_size(limit)
    if a == b:
        return '{:,} bytes'.format(n), '{:,} bytes'.format(limit)
    return a, b


class Finding(NamedTuple):
    kind: str   # 'key' | 'deny' | 'name' | 'size' | 'scan'
    msg: str


ARCHIVE_SCAN_LIMIT = 500_000_000   # bytes of decompressed content we are willing to scan (zip-bomb guard)
CHUNK = 1 << 20
OVERLAP = 512                      # a match this short is never cut in two by the pieces of a very long line
LINE_END_RE = re.compile(rb'\r\n|\r|\n')   # a line ends at LF, CRLF or a lone CR: a CRLF file is scanned like an LF one


def load_deny(paths: Any) -> Optional[Pattern[str]]:
    """Compile the deny list(s) (one path or a list of paths; the patterns of all of them apply). Returns None when
    there is no pattern at all. A missing file is an error: an absent list must be a decision (an empty file is
    fine), not an accident. So is a file that is not UTF-8: read with some characters replaced, its patterns would
    quietly stop matching what they were written for."""
    if isinstance(paths, (str, Path)) or paths is None:
        paths = [paths]
    pats: List[str] = []
    for path in paths:
        if path is None or not Path(path).exists():
            raise PigeonError('deny list not found: %s\n  Create it (an empty file with comments is fine); see '
                              'templates/deny.example.txt. It lists strings that must never leave your side.' % path)
        try:
            text = Path(path).read_bytes().decode('utf-8-sig')
        except UnicodeDecodeError as e:
            raise PigeonError('%s is not valid UTF-8 (first bad byte at offset %d). Save it as UTF-8: a deny list '
                              'that is read with characters replaced would stop protecting without a word.' % (path, e.start))
        for n, ln in enumerate(text.replace('\r\n', '\n').replace('\r', '\n').split('\n'), start=1):
            ln = ln.strip()
            if not ln or ln.startswith('#'):
                continue
            try:
                re.compile(ln)
            except re.error as e:
                raise PigeonError('%s line %d is not a valid regular expression: %s' % (path, n, e))
            pats.append(ln)
    if not pats:
        return None
    try:
        return re.compile('|'.join('(?:%s)' % p for p in pats), re.IGNORECASE)
    except re.error as e:
        raise PigeonError('the deny list patterns cannot be combined (%s). A flag such as (?i) belongs in none of '
                          'them: matching is case-insensitive anyway.' % e)


def _scan_stream(label: str, chunks, deny: Optional[Pattern[str]], findings: List[Finding]) -> None:
    """Scan a byte stream line by line. A very long "line" (binary data, minified JSON) is scanned in pieces that
    overlap by OVERLAP bytes, so a match shorter than that is never cut in two; a line that was cut counts once."""
    st = {'line': 0, 'keyhits': 0, 'denyhits': 0, 'key': False, 'deny': False}
    first_key: List[int] = []
    first_deny: List[int] = []                  # line numbers only: what matched is what the list exists to keep in

    def feed(piece: bytes, continued: bool = False) -> None:
        if not continued:
            st['line'] += 1
            st['key'] = st['deny'] = False
        if not st['key'] and KEY_RE.search(piece):
            st['key'] = True
            st['keyhits'] += 1
            if len(first_key) < 3:
                first_key.append(st['line'])
        if deny is not None and not st['deny']:
            if deny.search(piece.decode('utf-8', 'replace')):
                st['deny'] = True
                st['denyhits'] += 1
                if len(first_deny) < 3:
                    first_deny.append(st['line'])

    tail = b''
    cut = False                                 # the tail is the end of a line whose beginning was scanned already
    for chunk in chunks:
        data, hold = tail + chunk, b''
        if data.endswith(b'\r'):                # maybe the first half of a CRLF whose second half starts the next piece:
            data, hold = data[:-1], b'\r'       # not a line end yet (it would count the one CRLF as two, and shift every
        parts = LINE_END_RE.split(data)         # line number after it)
        tail = parts.pop() + hold               # the last, possibly incomplete, line
        for ln in parts:
            feed(ln, cut)
            cut = False
        if len(tail) > 4 * CHUNK:
            feed(tail, cut)
            tail, cut = tail[-OVERLAP:], True
    if tail.endswith(b'\r'):                    # the end of the data settles the hold-back: that CR was a line end, so the
        feed(tail[:-1], cut)                    # line before it is whole (`^word$` must match it, as it does before a LF)
    elif tail or cut:
        feed(tail, cut)
    if st['keyhits']:
        findings.append(Finding('key', '%s: %d line(s) look like a key or token (line %s)'
                                % (label, st['keyhits'], ', '.join(str(x) for x in first_key))))
    if st['denyhits']:
        # the line numbers say where to look; the text that matched is not repeated here: a message like this one gets
        # copied (into a chat, a ticket, an agent's notes), and the deny list is what must not leave the machine
        findings.append(Finding('deny', '%s: %d line(s) match your deny list (line %s)'
                                % (label, st['denyhits'], ', '.join(str(x) for x in first_deny))))


def _file_chunks(path: str):
    with open(path, 'rb') as f:
        while True:
            c = f.read(CHUNK)
            if not c:
                return
            yield c


def _member_chunks(fh):
    while True:
        c = fh.read(CHUNK)
        if not c:
            return
        yield c


def size_finding(name: str, size: int, max_bytes: int) -> Finding:
    return Finding('size', '%s: %s is over the %s limit; send big files another way (a file share or a '
                   'download link) and put the link in the letter' % ((name,) + size_pair(size, max_bytes)))


def scan_bytes(label: str, data: bytes, deny: Optional[Pattern[str]]) -> List[Finding]:
    """The same line-by-line checks for text that is already in memory (the letter itself)."""
    findings: List[Finding] = []
    _scan_stream(label, [data], deny, findings)
    return findings


def scan_file(path: str, deny: Optional[Pattern[str]], max_bytes: int) -> List[Finding]:
    """All problems found in one file (empty list: clean)."""
    findings: List[Finding] = []
    name = os.path.basename(path)
    if KEYFILE_NAME_RE.match(name):
        findings.append(Finding('name', '%s: the file name looks like key material' % name))
        return findings
    size = os.path.getsize(path)
    if size > max_bytes:
        findings.append(size_finding(name, size, max_bytes))
        return findings
    lower = name.lower()
    try:
        if lower.endswith(('.tar.gz', '.tgz', '.tar', '.tar.bz2', '.tar.xz')):
            scanned = 0
            with tarfile.open(path, 'r:*') as tf:
                for m in tf:
                    if not m.isfile():
                        continue
                    if KEYFILE_NAME_RE.match(os.path.basename(m.name)):
                        findings.append(Finding('name', '%s: contains %s, which looks like key material' % (name, m.name)))
                        continue
                    scanned += m.size
                    if scanned > ARCHIVE_SCAN_LIMIT:
                        findings.append(Finding('scan', '%s: too large to scan inside (over %d MB unpacked)'
                                                % (name, ARCHIVE_SCAN_LIMIT // 1_000_000)))
                        break
                    fh = tf.extractfile(m)
                    if fh is not None:
                        _scan_stream('%s:%s' % (name, m.name), _member_chunks(fh), deny, findings)
        elif lower.endswith('.zip'):
            scanned = 0
            with zipfile.ZipFile(path) as zf:
                for zi in zf.infolist():
                    if zi.is_dir():
                        continue
                    if KEYFILE_NAME_RE.match(os.path.basename(zi.filename)):
                        findings.append(Finding('name', '%s: contains %s, which looks like key material' % (name, zi.filename)))
                        continue
                    if zi.flag_bits & 0x1:
                        findings.append(Finding('scan', '%s: %s is encrypted; a file we cannot look into is not sent'
                                                % (name, zi.filename)))
                        continue
                    scanned += zi.file_size
                    if scanned > ARCHIVE_SCAN_LIMIT:
                        findings.append(Finding('scan', '%s: too large to scan inside (over %d MB unpacked)'
                                                % (name, ARCHIVE_SCAN_LIMIT // 1_000_000)))
                        break
                    with zf.open(zi) as fh:
                        _scan_stream('%s:%s' % (name, zi.filename), _member_chunks(fh), deny, findings)
        else:
            _scan_stream(name, _file_chunks(path), deny, findings)
    except Exception as e:          # noqa: BLE001 -- fail closed: whatever stops the scan, the file is not sent
        findings.append(Finding('scan', '%s: cannot be scanned (%s); a file we cannot look into is not sent'
                                % (name, type(e).__name__)))
    return findings


def check_summary(body: str) -> Optional[str]:
    """None when the FIRST line of the body is `摘要：…` / `Summary: …` and short; else what is wrong. (Not "the first
    line that is not empty": the protocol says the first line, and a reader's tool may look at nothing else.)"""
    first = (body.splitlines() or [''])[0]
    m = SUMMARY_RE.match(first.strip())
    s = m.group(1).strip() if m else None
    if s is None:
        return ('the first line of the letter must be `摘要：<one sentence>` (or `Summary: <one sentence>`): '
                'it is what the reader sees in a notification')
    if len(s) > SUMMARY_MAX:
        return 'the summary line is %d characters; keep it to one short sentence (at most %d)' % (len(s), SUMMARY_MAX)
    return None
