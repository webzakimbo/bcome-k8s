from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from rich.console import Group, RenderableType
from rich.text import Text

_JSON_KEY = re.compile(r'^(\s*)("(?:[^"\\]|\\.)*")(: )(.*)$')


@dataclass(frozen=True)
class Response:
    status: int
    reason: str
    headers: dict[str, str]
    text: str
    elapsed_ms: int = 0
    _json: Any = field(default=None, repr=False, compare=False)

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except (json.JSONDecodeError, TypeError):
            return None


def request(
    method: str,
    url: str,
    query: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    body: Any = None,
    timeout: float = 60.0,
) -> Response:
    """One HTTP request. Failures to connect come back as status 0, never as exceptions."""
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    all_headers = dict(headers or {})
    data: bytes | None = None
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
        all_headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, str):
        data = body.encode()
    elif isinstance(body, bytes):
        data = body
    req = urllib.request.Request(url, data=data, headers=all_headers, method=method)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _response(resp.status, resp.reason, dict(resp.headers), resp.read(), started)
    except urllib.error.HTTPError as exc:
        return _response(exc.code, str(exc.reason), dict(exc.headers or {}), exc.read(), started)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return Response(0, "", {}, str(getattr(exc, "reason", exc)), _elapsed(started))


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _response(status: int, reason: str, headers: dict[str, str], raw: bytes, started: float) -> Response:
    return Response(status, reason, headers, raw.decode(errors="replace"), _elapsed(started))


def response_view(resp: Response) -> RenderableType:
    if resp.status == 0:
        status = Text("no response", "bc.error")
    else:
        style = "bc.success" if 200 <= resp.status < 300 else ("bc.error" if resp.status >= 500 else "bc.warning")
        status = Text(f"{resp.status} {resp.reason}".strip(), style)
    line = Text.assemble("    ", ("status", "bc.muted"), "   ", status)
    if resp.elapsed_ms:
        line.append(f"   {resp.elapsed_ms} ms", "bc.muted")
    parts: list[RenderableType] = [Text(""), line, Text("")]
    data = resp.json()
    if data is not None:
        parts.append(_json_text(data))
    elif resp.text:
        parts.append(Text(resp.text.rstrip(), "bc.muted" if resp.status == 0 else "bc.value"))
    return Group(*parts)


def _json_text(data: Any) -> Text:
    out = Text()
    for line in json.dumps(data, indent=2, ensure_ascii=False).splitlines():
        match = _JSON_KEY.match(line)
        out.append("    ")
        if match:
            indent, key, sep, value = match.groups()
            out.append(indent)
            out.append(key, "bc.key")
            out.append(sep)
            out.append(value, "bc.value")
        else:
            out.append(line, "bc.value")
        out.append("\n")
    out.rstrip()
    return out
