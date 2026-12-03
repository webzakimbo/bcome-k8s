from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Iterator

import pytest

from bcome.http import Response, request, response_view
from bcome.ui.theme import make_console


class Echo(BaseHTTPRequestHandler):
    def _reply(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        status = 404 if self.path.startswith("/missing") else 200
        payload = json.dumps({"method": self.command, "path": self.path, "body": body,
                              "header": self.headers.get("x-test", "")}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = _reply

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def server() -> Iterator[int]:
    httpd = HTTPServer(("127.0.0.1", 0), Echo)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()


def plain(renderable: object) -> str:
    buf = io.StringIO()
    make_console(file=buf, force_terminal=False, width=120).print(renderable)
    return buf.getvalue()


class TestRequest:
    def test_get_with_query_and_headers(self, server: int) -> None:
        resp = request("GET", f"http://127.0.0.1:{server}/store", query={"a": "1 2"}, headers={"x-test": "yes"})
        assert resp.status == 200
        data = resp.json()
        assert data["path"] == "/store?a=1+2"
        assert data["header"] == "yes"

    def test_post_json_body(self, server: int) -> None:
        resp = request("POST", f"http://127.0.0.1:{server}/x", body={"k": "v"})
        assert json.loads(resp.json()["body"]) == {"k": "v"}

    def test_http_errors_are_responses(self, server: int) -> None:
        assert request("GET", f"http://127.0.0.1:{server}/missing").status == 404

    def test_connection_failure_is_status_zero(self) -> None:
        resp = request("GET", "http://127.0.0.1:9/never", timeout=1)
        assert resp.status == 0
        assert resp.text

    def test_json_of_non_json(self) -> None:
        assert Response(200, "OK", {}, "not json").json() is None


class TestResponseView:
    def test_success_with_json(self) -> None:
        out = plain(response_view(Response(200, "OK", {}, '{"itemId": "A1", "items": [1, 2]}')))
        assert "status   200 OK" in out
        assert '"itemId": "A1"' in out

    def test_error_status(self) -> None:
        assert "404 Not Found" in plain(response_view(Response(404, "Not Found", {}, "")))

    def test_connection_failure(self) -> None:
        out = plain(response_view(Response(0, "", {}, "Connection refused")))
        assert "no response" in out and "Connection refused" in out

    def test_plain_text_body(self) -> None:
        assert "hello [b]world[/b]" in plain(response_view(Response(500, "Server Error", {}, "hello [b]world[/b]")))

    def test_elapsed_is_shown(self) -> None:
        assert "12 ms" in plain(response_view(Response(200, "OK", {}, "", elapsed_ms=12)))
