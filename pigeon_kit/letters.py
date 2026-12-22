"""Letters: ids, headers, and how a mailbox tree is laid out. Pure functions, no io."""
from __future__ import annotations

import datetime
import re
from typing import Dict, List, Optional

# \Z and not $: `$` also matches in front of a newline at the end, and a name that git hands over with a newline in it
# (ls-tree -z does) must not pass for the name without it
LETTER_PATH_RE = re.compile(r'^([^/]+)/(outbox|inbox)/([^/.][^/]*)\.md\Z')
LETTER_ID_RE = re.compile(r'^\d{8}-\d{4}_[A-Za-z0-9][A-Za-z0-9._-]{0,60}\Z')
ID_TIME_RE = re.compile(r'^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})_')
SLUG_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,60}\Z')
PROJECT_SUBDIRS = ('outbox', 'inbox', 'files', 'status')
SUMMARY_RE = re.compile(r'^(?:摘要|Summary|summary)\s*[:：]\s*(\S.*)$')
SUMMARY_MAX = 80

# Files that can steer an agent session or run code when somebody opens or executes things inside the clone. The
# mailbox is data: any of these showing up (or changing) is reported to the human before the baseline moves.
STEER_RE = re.compile(
    # names that matter at any depth (the same set the original shell tool watched, plus a few agent / tool files)
    r'(^|/)(CLAUDE[^/]*|AGENTS[^/]*|GEMINI[^/]*|\.mcp\.json|\.envrc|\.gitmodules|mail|mailbox\.json|PROTOCOL\.md'
    r'|README\.md)$'
    # scripts matter at the top level only: attachments under <project>/files/ are data we handle one by one
    r'|^[^/]+\.(sh|bash|zsh|py|js|ts|rb|pl|ps1|bat|cmd)$'
    r'|(^|/)\.(claude|codex|cursor|github|vscode|devcontainer)(/|$)')


def make_id(slug: str, now: float, tz: datetime.timezone) -> str:
    return datetime.datetime.fromtimestamp(now, tz).strftime('%Y%m%d-%H%M') + '_' + slug


def letter_epoch(letter_id: str, tz: datetime.timezone) -> Optional[float]:
    """Letter ids are YYYYMMDD-HHMM_slug in the mailbox's own UTC offset."""
    m = ID_TIME_RE.match(letter_id)
    if not m:
        return None
    y, mo, d, h, mi = (int(x) for x in m.groups())
    try:
        return datetime.datetime(y, mo, d, h, mi, tzinfo=tz).timestamp()
    except ValueError:
        return None


def parse_tree(paths: List[str]) -> Dict[str, Dict[str, List[str]]]:
    """`git ls-tree -r --name-only` lines -> {project: {'outbox': [ids], 'inbox': [ids]}}.
    A top-level directory is a project when it has outbox/, inbox/, files/ or status/ in it."""
    projects: Dict[str, Dict[str, List[str]]] = {}
    for p in paths:
        if '/' not in p:
            continue
        top, rest = p.split('/', 1)
        if top.startswith('.') or rest.split('/', 1)[0] not in PROJECT_SUBDIRS:
            continue
        proj = projects.setdefault(top, {'outbox': [], 'inbox': []})
        m = LETTER_PATH_RE.match(p)
        # Only names that are letter ids are listed: `notes.md` in an inbox is not a letter, and a listed name that
        # `seen` refuses could never be marked as read. Folders pigeon cannot name are reported (unusable_folders),
        # files that are not letters likewise (odd_letter_files).
        if m and SLUG_RE.match(top) and LETTER_ID_RE.match(m.group(3)):
            proj[m.group(2)].append(m.group(3))
    for v in projects.values():
        v['outbox'].sort()
        v['inbox'].sort()
    return projects


def unusable_folders(paths: List[str]) -> List[str]:
    """Top-level folders that look like projects (they hold outbox/, inbox/, files/ or status/) but whose names pigeon
    cannot work with: spaces, non-ASCII, anything git has to quote. The letters in them are never listed, so the
    reader is told about them instead of left wondering where a letter went."""
    odd = set()
    for p in paths:
        if '/' not in p:
            continue
        top, rest = p.split('/', 1)
        if top.startswith('.') or rest.split('/', 1)[0] not in PROJECT_SUBDIRS:
            continue
        if not SLUG_RE.match(top):                      # the same rule as a project name
            odd.add(top)
    return sorted(odd)


def odd_letter_files(paths: List[str]) -> List[str]:
    """Markdown files in an inbox/ or outbox/ folder whose names are not letter ids (YYYYMMDD-HHMM_slug.md): they are
    not listed as letters, so whoever reads the mailbox is told that they exist."""
    odd = []
    for p in paths:
        m = LETTER_PATH_RE.match(p)
        if m and not m.group(1).startswith('.') and not LETTER_ID_RE.match(m.group(3)):
            odd.append(p)
    return sorted(odd)


def steering_files(paths: List[str]) -> List[str]:
    return sorted(p for p in paths if STEER_RE.search(p))


def format_letter(letter_id: str, frm: str, to: str, project: str, re_id: Optional[str], ltype: Optional[str],
                  attachments: List[str], time_str: str, body: str, auto: bool = False) -> str:
    head = ['---', 'id: %s' % letter_id, 'from: %s' % frm, 'to: %s' % to, 'project: %s' % project]
    if re_id:
        head.append('re: %s' % re_id)
    if ltype:
        head.append('type: %s' % ltype)
    if auto:
        head.append('auto: true')
    if attachments:
        head.append('attachments:' + ''.join(' files/%s' % a for a in attachments))
    head += ['time: %s' % time_str, '---']
    if body and not body.endswith('\n'):
        body += '\n'
    return '\n'.join(head) + '\n' + body


def parse_header(text: str) -> Dict[str, str]:
    """The `---` header block of a letter -> dict (values are plain strings; unknown keys are kept)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return {}
    out: Dict[str, str] = {}
    for ln in lines[1:60]:
        if ln.strip() == '---':
            return out
        if ':' in ln:
            k, _, v = ln.partition(':')
            out[k.strip()] = v.strip()
    return {}   # unterminated header: treat as no header


def body_of(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return text
    for i, ln in enumerate(lines[1:60], start=1):
        if ln.strip() == '---':
            return '\n'.join(lines[i + 1:]) + ('\n' if text.endswith('\n') else '')
    return text


def summary_of(body: str) -> Optional[str]:
    """The first non-empty line when it is a `摘要：…` / `Summary: …` line."""
    for ln in body.splitlines():
        if ln.strip():
            m = SUMMARY_RE.match(ln.strip())
            return m.group(1).strip() if m else None
    return None
