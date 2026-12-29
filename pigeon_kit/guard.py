"""Outbound checks: nothing leaves this machine through `pigeon send` without passing them.

What is checked (all before anything is written to the repository):
  * file names that look like key material (.env, *.pem, id_rsa*, id_ed25519*), also inside tar / zip archives;
  * well-known secret formats (API keys, tokens, private keys) in the body, in attachments, inside archives (Office files
    are zip archives too) and compressed files, and in the text on the pages of a PDF, where a program that reads PDF
    files is installed (where none is, `send` says so);
  * the user's own deny list (regular expressions, one per line: internal host names, internal domains, account
    names, paths ...), case-insensitive the way Python's `re.IGNORECASE` is: letters that have one upper- and one
    lower-case form match each other in any script (`É` and `é`), a letter whose case change is a different number of
    letters does not (`ß` is not `SS`: a list that must catch both spells both);
  * the size of every file;
  * the summary line of the letter.

What is checked is what is sent: `pigeon send` copies each file once into a private folder, checks that copy and sends
that copy (see mail.send_letter), so a file that changes between the check and the send cannot slip through.

`pigeon scan` checks files that leave another way (an upload) the way an attachment is checked, their names included, and
sends nothing: it prints the sha256 of the copy it checked (see mail.scan_files). Nothing makes anybody run it.

The checks reduce accidents; they cannot recognise every secret or every company-internal fact. The human
decides what gets sent; see SECURITY.md.
"""
from __future__ import annotations

import bz2
import gzip
import hashlib
import html
import itertools
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Pattern, Tuple

from .letters import SUMMARY_MAX, SUMMARY_RE
from .util import KEY_PATTERNS, PigeonError

# The formats that are very unlikely to be anything but a credential: KEY_PATTERNS, kept in util.py (an address is looked
# at with the same ones).
KEY_RE = re.compile('|'.join('(?:%s)' % p for p in KEY_PATTERNS).encode())
KEYFILE_NAME_RE = re.compile(r'^(?:\.env.*|.*\.pem|id_rsa.*|id_ed25519.*|id_ecdsa.*|.*\.p12|.*\.pfx)$',
                             re.IGNORECASE | re.DOTALL)   # not case sensitive: ID_RSA and cert.PEM are key files too; and a
#                                                          name can have a line break in it (a member of an archive, a file on disk)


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
    kind: str   # 'key' | 'deny' | 'name' | 'size' | 'scan' | 'note' (nothing was found, but not everything could be looked at)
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
            except (re.error, OverflowError, RecursionError) as e:
                raise PigeonError('%s line %d is not a valid regular expression: %s' % (path, n, e))
            pats.append(ln)
    if not pats:
        return None
    try:
        return re.compile('|'.join('(?:%s)' % p for p in pats), re.IGNORECASE)
    except (re.error, OverflowError, RecursionError) as e:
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


class TooLarge(Exception):
    """More comes out of a compressed file than ARCHIVE_SCAN_LIMIT."""


def _unpacked(chunks):
    """What one compressed file holds, piece by piece, up to the limit."""
    size = 0
    for c in chunks:
        size += len(c)
        if size > ARCHIVE_SCAN_LIMIT:
            raise TooLarge()
        yield c


TAR_NAMES = ('.tar.gz', '.tgz', '.tar', '.tar.bz2', '.tar.xz')
UNPACK = {'.gz': gzip.open, '.bz2': bz2.open, '.xz': lzma.open}           # one compressed file, a log say
# What somebody has to open to see what is in it: the usual name, and how such a file begins, whatever its name.
PACKED = {'.zip': (b'PK\x03\x04',), '.gz': (b'\x1f\x8b\x08',), '.bz2': tuple(b'BZh%d1AY&SY' % n for n in range(1, 10)),
          '.xz': (b'\xfd7zXZ\0',), '.7z': (b"7z\xbc\xaf'\x1c",), '.rar': (b'Rar!\x1a\x07',), '.zst': (b'(\xb5/\xfd',),
          '.pdf': (b'%PDF-',),
          '.doc': (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',)}                # and .xls, .ppt, and any Office file with a password


def _packed(name: str, head: bytes) -> bool:
    """By the first bytes; by the name too, for there are files that begin with something else (a program in front of a zip)."""
    return head.startswith(sum(PACKED.values(), ())) or name.lower().endswith(('.tar', '.jar', '.pyz') + tuple(PACKED))


def _scan_member(archive: str, name: str, fh, deny: Optional[Pattern[str]], findings: List[Finding], packed: List[str]) -> None:
    """One file of an archive. One level is opened: a file that is packed itself is named in `packed`."""
    head = fh.read(16)
    if _packed(name, head):
        packed.append(name)
    _scan_stream('%s:%s' % (archive, name), itertools.chain([head], _member_chunks(fh)), deny, findings)


def _note_inside(name: str, packed: List[str], findings: List[Finding]) -> None:
    """Say which files in an archive nobody has looked into."""
    if packed:
        findings.append(Finding('note', '%s: what is in %s%s was not checked (only one level is opened)' % (
            name, ', '.join(packed[:3]), ' and %d more' % (len(packed) - 3) if len(packed) > 3 else '')))


# In the XML of an Office file a word can be cut in pieces by tags (Word does it wherever somebody has edited), and `&` is
# `&amp;`. What a reader sees instead of a tag: a new line after a paragraph, a cell, a string of a sheet, a break; a space
# (LibreOffice counts them when there are several); a hyphen (Word's own, that ends no line); or nothing.
AS_SHOWN = ((re.compile(rb'</(?:\w+:)?(?:p|h|si|is|c|f|v|tc|tr|row)>|<(?:\w+:)?(?:br|cr|tab|line-break)\b[^<>]*>'), b'\n'),
            (re.compile(rb'<text:s\b[^<>]*>'), b' '),
            (re.compile(rb'<(?:\w+:)?noBreakHyphen\b[^<>]*>'), b'-'),
            (re.compile(rb'<[^<>]*>'), b''))
DELETED_RE = re.compile(rb'<(?:\w+:)?delText\b[^<>]*>[^<>]*')
TAG_WITH_ENTITY_RE = re.compile(rb'<[^<>&]*&[^<>]*>')


def _words(chunks):
    """What a reader sees of an XML file, piece by piece."""
    def decoded(xml: bytes) -> bytes:
        return html.unescape(xml.decode('utf-8', 'replace')).encode('utf-8', 'replace')

    def shown(xml: bytes) -> bytes:
        for tag, sign in AS_SHOWN:
            xml = tag.sub(sign, xml)
        return decoded(xml)

    def piece(xml: bytes) -> bytes:
        views = [shown(xml)]
        kept = DELETED_RE.sub(b'', xml)                 # what was deleted while changes were tracked is still in the file:
        if kept != xml:                                 # Word shows the line with it, or without it
            views.append(shown(kept))
        views += [decoded(tag) for tag in TAG_WITH_ENTITY_RE.findall(xml)]        # the name of a sheet, what a picture shows
        return b'\n'.join(views)

    rest = b''
    for chunk in chunks:
        data = rest + chunk
        ends = [m.end() for m in AS_SHOWN[0][0].finditer(data, max(0, len(data) - (1 << 16)))]
        if ends or len(data) > 4 * CHUNK:
            cut = ends[-1] if ends else data.rfind(b'>') + 1 or len(data)         # (a tag may go on in the next piece)
            yield piece(data[:cut])
            data = data[cut:]
        rest = data
    yield piece(rest)


# The programs that know what is written in a PDF, the best one first: each is run in an empty folder, where it leaves the
# text of the file, a page in each file or a form feed after each page.
PDF_READERS = (('pdftotext', ('-q', '-enc', 'UTF-8', '{pdf}', '1')),
               ('gs', ('-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-sDEVICE=txtwrite', '-sOutputFile=%d', '{pdf}')))
PDF_TIMEOUT_S = 180
PDF_TEXT_LIMIT = 50_000_000                              # bytes of text: more than 10,000 pages
_pdf_seen: Dict[Tuple[str, Optional[Pattern[str]]], List[Finding]] = {}               # one `send` scans the same file twice


def pdf_readers() -> List[Tuple[str, Tuple[str, ...]]]:
    """Those of PDF_READERS that are installed here: where each of them is, and its arguments."""
    found = [(shutil.which(name), args) for name, args in PDF_READERS]
    return [(program, args) for program, args in found if program]


def _written(folder: str) -> int:
    size = 0
    for name in os.listdir(folder):
        try:
            size += os.path.getsize(os.path.join(folder, name))
        except OSError:                                  # gone again
            pass
    return size


def _ran(command: List[str], folder: str) -> bool:
    """Whether one of PDF_READERS has done its work. It is stopped when it takes too long or writes too much."""
    end = time.monotonic() + PDF_TIMEOUT_S
    p = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while True:
            try:
                return p.wait(timeout=0.2) == 0 and _written(folder) <= PDF_TEXT_LIMIT
            except subprocess.TimeoutExpired:
                if time.monotonic() > end or _written(folder) > PDF_TEXT_LIMIT:
                    return False
    finally:
        p.kill()                                         # (nothing happens when it has ended)
        p.wait()


def _pdf_pages(path: str) -> Tuple[List[bytes], str]:
    """The text on every page of a PDF; when it cannot be had, why. (In the file itself the pages are compressed, and their
    letters are numbers of glyphs: a scan of its bytes sees hardly anything of what a reader sees.)"""
    readers = pdf_readers()
    for program, args in readers:
        with tempfile.TemporaryDirectory(prefix='pigeon-pdf-') as d:
            try:
                if not _ran([program] + [a.replace('{pdf}', os.path.abspath(path)) for a in args], d):
                    continue
            except OSError:
                continue
            pages: List[bytes] = []
            for name in sorted(os.listdir(d), key=int):
                parts = (Path(d) / name).read_bytes().split(b'\f')
                pages += parts[:-1] if len(parts) > 1 and not parts[-1].strip() else parts
            if pages:
                return pages, ''
    return [], ('it could not be read: is it encrypted, broken or very long?' if readers else
                'neither `pdftotext` (poppler) nor `gs` (Ghostscript) is installed here')


def _scan_pdf(name: str, path: str, deny: Optional[Pattern[str]], findings: List[Finding]) -> None:
    """The same checks for the text on the pages of a PDF. What was found is given by page: that is what a person can look up."""
    h = hashlib.sha256()
    for c in _file_chunks(path):
        h.update(c)
    key = (h.hexdigest(), deny)
    if key not in _pdf_seen:
        _pdf_seen[key] = _look_into_pdf(path, deny)
    findings += [Finding(kind, '%s: %s' % (name, what)) for kind, what in _pdf_seen[key]]


def _look_into_pdf(path: str, deny: Optional[Pattern[str]]) -> List[Finding]:
    """What there is to say about a PDF (the name of the file is not in it)."""
    def some(numbers: List[int]) -> str:
        return ', '.join(str(n) for n in numbers[:5]) + (', ...' if len(numbers) > 5 else '')

    pages, why = _pdf_pages(path)
    empty = [n for n, page in enumerate(pages, start=1) if not page.strip()]
    if pages and len(empty) == len(pages):
        why = 'no text was found in it: a scan, or pictures of text'
    if why:
        return [Finding('note', 'what is written in this PDF was not checked (%s)' % why)]
    found: List[Finding] = []
    if empty:
        found.append(Finding('note', 'what is on page %s of this PDF was not checked (no text was found there: a scan, a '
                                     'picture, or nothing at all)' % some(empty)))
    hits: Dict[str, List[int]] = {}
    for n, page in enumerate(pages, start=1):
        for kind in {f.kind for f in scan_bytes('page', page, deny)}:
            hits.setdefault(kind, []).append(n)
    for kind, what in (('key', 'holds what looks like a key or token'), ('deny', 'matches your deny list')):
        if kind in hits:
            found.append(Finding(kind, 'the text on %d page(s) %s (page %s)' % (len(hits[kind]), what, some(hits[kind]))))
    return found


def size_finding(name: str, size: int, max_bytes: int) -> Finding:
    return Finding('size', '%s: %s is over the %s limit; send big files another way (a file share or a '
                   'download link) and put the link in the letter' % ((name,) + size_pair(size, max_bytes)))


def scan_bytes(label: str, data: bytes, deny: Optional[Pattern[str]]) -> List[Finding]:
    """The same line-by-line checks for text that is already in memory (the letter itself)."""
    findings: List[Finding] = []
    _scan_stream(label, [data], deny, findings)
    return findings


def scan_file(path: str, deny: Optional[Pattern[str]], max_bytes: int) -> List[Finding]:
    """All problems found in one file (empty list: clean), and what could not be looked at (kind 'note')."""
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
        with open(path, 'rb') as f:
            head = f.read(16)
        if not lower.endswith(TAR_NAMES + ('.zip',)):
            # The bytes of the file as they are, whatever it is and whatever is found in it below: an address in a PDF, the name
            # that a compressed file keeps, a line in front of a zip file (a .pyz has one).
            _scan_stream(name, _file_chunks(path), deny, findings)
        scanned = 0
        packed: List[str] = []
        if lower.endswith(TAR_NAMES):
            with tarfile.open(path, 'r:*') as tf:
                for m in tf:
                    if not m.isfile():
                        continue
                    if KEYFILE_NAME_RE.match(os.path.basename(m.name)):
                        findings.append(Finding('name', '%s: contains %s, which looks like key material' % (name, m.name)))
                        continue
                    scanned += m.size
                    if scanned > ARCHIVE_SCAN_LIMIT:
                        raise TooLarge()
                    fh = tf.extractfile(m)
                    if fh is not None:
                        _scan_member(name, m.name, fh, deny, findings, packed)
        elif lower.endswith('.pdf') or head.startswith(PACKED['.pdf']):       # (before zip: a PDF with a zip attached is one too)
            _scan_pdf(name, path, deny, findings)
        elif lower.endswith('.zip') or head.startswith(PACKED['.zip']) or zipfile.is_zipfile(path):       # (.docx, .jar ...)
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
                        raise TooLarge()
                    words: List[Finding] = []
                    if zi.filename.lower().endswith(('.xml', '.rels')):
                        with zf.open(zi) as fh:
                            _scan_stream('%s:%s' % (name, zi.filename), _words(_member_chunks(fh)), deny, words)
                    whole: List[Finding] = []                           # (in XML also what is in the tags: a link, a name)
                    with zf.open(zi) as fh:
                        _scan_member(name, zi.filename, fh, deny, whole, packed)
                    findings += words + [f for f in whole if f.kind not in {w.kind for w in words}]
        elif lower.endswith(tuple(UNPACK)):
            with UNPACK[os.path.splitext(lower)[1]](path) as fh:
                inside, head = os.path.splitext(name)[0], fh.read(16)
                if _packed(inside, head):
                    packed.append(inside)
                _scan_stream('%s:%s' % (name, inside), _unpacked(itertools.chain([head], _member_chunks(fh))), deny, findings)
        elif _packed(name, head):
            findings.append(Finding('note', '%s: what is inside was not checked (files of this kind are not opened)' % name))
        _note_inside(name, packed, findings)
    except TooLarge:
        findings.append(Finding('scan', '%s: too large to scan inside (over %d MB unpacked)'
                                % (name, ARCHIVE_SCAN_LIMIT // 1_000_000)))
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
        return ('the first line of the letter must be `Summary: <one sentence>` (or `摘要：<one sentence>`): '
                'it is the first thing the reader sees')
    if len(s) > SUMMARY_MAX:
        return 'the summary line is %d characters; keep it to one short sentence (at most %d)' % (len(s), SUMMARY_MAX)
    return None
