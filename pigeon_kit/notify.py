"""Notifications: how the sentinel reaches a human. Two kinds, both configured in config.json:

  {"command": ["/path/to/tool", "--flag", "{message}"], "stdin": false, "timeout": 60}
      runs the command (no shell); `{message}` in the arguments (not in the program name) is replaced by the text, or
      the text goes to stdin when "stdin": true.
      Anything that can send a message works: a desktop notifier, a chat CLI, `mail`, a phone push tool ...

  {"webhook": {"kind": "slack" | "discord" | "ntfy" | "json", "url_file": "~/.config/pigeon/webhook.url"}}
      posts to a URL read from a private file (or from the environment variable named in "url_env": the resident
      sentinel starts with a clean environment and inherits only the variable(s) the configuration names this way, from
      the shell that starts it): the URL is a secret and never goes into config.json or the logs.
      The webhook has to answer 2xx itself: a redirect is never followed (a POST that is redirected would arrive
      somewhere else as a body-less GET, and a page there that answers 200 would count as "told").

The text only ever contains what the sentinel itself wrote (mailbox alias, project, letter id, counts), cleaned of
markup; never the body of a letter.
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import proc
from .util import expand


def configured(spec: Optional[Dict[str, Any]]) -> bool:
    return isinstance(spec, dict) and bool(spec.get('command') or spec.get('webhook'))


def describe(spec: Optional[Dict[str, Any]]) -> str:
    if not configured(spec):
        return 'none'
    if spec.get('command'):
        return 'command: %s' % os.path.basename(str(spec['command'][0]))
    return 'webhook: %s' % (spec['webhook'].get('kind') or 'json')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Answer every redirect with its own status instead of following it (see the module text)."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


OUTPUT_KEEP = 4096          # what is kept of a command's output: its failure reason is shown shortened anyway


def url_problem(url: str) -> Optional[str]:
    """Why `url` cannot be posted to (None: it can). http or https, a host, and in the whole text not one space or
    other whitespace and no character that cannot be printed (control, format and separator characters of any script:
    a line break, a tab, U+0080, a zero-width space, a no-break space ...). Nothing is trimmed or repaired: such a
    character is a mistake in the file or the variable, and it is better said than papered over. The URL is a secret:
    the reason names the kind of character and where it is, never the text."""
    if not url:
        return 'webhook url missing'
    for i, c in enumerate(url):
        if c.isspace() or not c.isprintable():
            return ('webhook url has %s at position %d (nothing is trimmed: take it out of the file or the variable)'
                    % ('a space' if c == ' ' else 'whitespace or an invisible character (U+%04X)' % ord(c), i + 1))
    try:
        u = urllib.parse.urlsplit(url)
        if u.scheme in ('http', 'https') and u.hostname:
            return None
    except ValueError:
        pass
    return 'webhook url missing or not http(s)'


def _usable_url(url: str) -> bool:
    return url_problem(url) is None


def _url_from_file(path: str) -> str:
    """The text of a url file: what an editor or `echo` leaves is one line end after the address, and exactly that one
    is dropped; any other whitespace around the address is left for `url_problem` to refuse."""
    text = Path(path).read_text(encoding='utf-8')
    for end in ('\r\n', '\n'):
        if text.endswith(end):
            return text[:-len(end)]
    return text


def send(spec: Dict[str, Any], message: str) -> Tuple[bool, str]:
    """(ok, short reason). Never raises."""
    try:
        if spec.get('command'):
            argv = [str(expand(a)) if i == 0 else str(a) for i, a in enumerate(spec['command'])]
            use_stdin = bool(spec.get('stdin'))
            if not use_stdin:       # the program itself (argv[0]) is never rewritten: the text comes from outside
                argv = argv[:1] + [a.replace('{message}', message) for a in argv[1:]]
            # a command that deliberately leaves a job of its own behind (`... &`) is not the sentinel's to end
            r = proc.run_group(argv, input_text=message if use_stdin else None,
                               timeout=float(spec.get('timeout', 60)), stdin_null=not use_stdin, keep=OUTPUT_KEEP,
                               reap_group=False)
            return r.returncode == 0, ('exit %d: %s' % (r.returncode, (r.stderr or r.stdout).strip()[:160])
                                       if r.returncode else 'ok')
        wh = spec.get('webhook') or {}
        url = ''
        if wh.get('url_env'):
            name = str(wh['url_env'])
            url = os.environ.get(name, '')
            if not url and not wh.get('url_file'):
                return False, 'environment variable %s is not set in this process' % name
        if not url and wh.get('url_file'):
            url = _url_from_file(str(expand(wh['url_file'])))
        problem = url_problem(url)
        if problem:
            return False, problem
        kind = str(wh.get('kind') or 'json')
        if kind == 'slack':
            body, ctype = json.dumps({'text': message}).encode('utf-8'), 'application/json; charset=utf-8'
        elif kind == 'discord':
            body, ctype = json.dumps({'content': message[:1900]}).encode('utf-8'), 'application/json; charset=utf-8'
        elif kind == 'ntfy':
            body, ctype = message.encode('utf-8'), 'text/plain; charset=utf-8'
        else:
            body, ctype = json.dumps({'message': message}).encode('utf-8'), 'application/json; charset=utf-8'
        req = urllib.request.Request(url, data=body, headers={'Content-Type': ctype}, method='POST')
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=float(spec.get('timeout', 30))) as resp:
            return 200 <= resp.status < 300, 'http %d' % resp.status
    except urllib.error.HTTPError as e:           # any other answer than 2xx, a redirect included
        e.close()
        return False, 'http %d%s' % (e.code, ' (a redirect: not followed)' if 300 <= e.code < 400 else '')
    except subprocess.TimeoutExpired as e:
        return False, 'timed out after %d s' % int(e.timeout or 0)
    except Exception as e:      # noqa: BLE001 - "never raises" is the contract: a broken channel must not stop the sentinel
        return False, type(e).__name__
