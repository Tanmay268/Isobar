"""HTTP server for the dashboard. Standard library only, so the pinned dependencies do not change.

The server binds to the loopback address by default. When it is bound to another address (for
example inside a container) the Host check is off and the caller is responsible for who can reach
the port. Requests are limited in size, responses carry security headers and the pages load no
external resource.
"""

from __future__ import annotations

import mimetypes
import os
import re
import sys
import traceback
import webbrowser
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

import orjson

from isobar import __version__
from isobar.errors import InputError, IsobarError
from isobar.web import api
from isobar.web.api import ApiError
from isobar.web.jobs import JobManager

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = int(float(os.environ.get("ISOBAR_MAX_BODY_MB", "64")) * 1024 * 1024)
LOOPBACK = {"127.0.0.1", "localhost", "::1"}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "frame-src 'self' blob:; base-uri 'none'; form-action 'self'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "SAMEORIGIN",
}

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

Body = bytes | Iterator[bytes]
Response = tuple[int, dict[str, str], Body]


class Dashboard:
    """Routes requests to the API functions. One instance serves all connections."""

    def __init__(self, loopback_only: bool) -> None:
        self.jobs = JobManager()
        self.loopback_only = loopback_only
        self.log = sys.stderr
        self.get_routes: list[tuple[re.Pattern[str], Callable[..., Response]]] = []
        self.post_routes: list[tuple[re.Pattern[str], Callable[..., Response]]] = []
        self._register()

    # -- registration ---------------------------------------------------------------------------

    def _get(self, pattern: str, fn: Callable[..., Response]) -> None:
        self.get_routes.append((re.compile(f"^{pattern}$"), fn))

    def _post(self, pattern: str, fn: Callable[..., Response]) -> None:
        self.post_routes.append((re.compile(f"^{pattern}$"), fn))

    def _register(self) -> None:
        j = self.jobs
        self._get("/api/meta", lambda **_: _json(api.meta()))
        self._get("/api/reports", lambda **_: _json(api.reports()))
        self._get("/api/docs", lambda **_: _json(api.docs_list()))
        self._get(r"/api/docs/(?P<name>[A-Za-z0-9_\-]+)", lambda name, **_: _json(api.doc(name)))
        self._get(r"/api/samples/(?P<name>[A-Za-z0-9_.\-]+)", lambda name, **_: _text(api.sample_text(name)))
        self._get(r"/api/jobs/(?P<id>[0-9a-f]+)", lambda id, **_: _json(api.job_status(j.get(id))))
        self._get(
            r"/api/jobs/(?P<id>[0-9a-f]+)/rows",
            lambda id, query, **_: _json(api.batch_rows(j.get(id), query)),
        )
        self._get(r"/api/jobs/(?P<id>[0-9a-f]+)/download", lambda id, query, **_: self._download(id, query))
        self._post("/api/price", lambda body, **_: _json(api.price(body)))
        self._post("/api/schedule", lambda body, **_: _json(api.schedule(body)))
        self._post("/api/daycount", lambda body, **_: _json(api.daycount(body)))
        self._post("/api/calendar", lambda body, **_: _json(api.calendar(body)))
        self._post("/api/elasticity", lambda body, **_: _json(api.elasticity(body)))
        self._post("/api/batch", lambda body, **_: _json(api.batch_start(body, j, self.log), 202))
        self._post("/api/determinism", lambda body, **_: _json(api.determinism_start(body, j, self.log), 202))
        self._post("/api/verify", lambda body, **_: _json(api.verify_start(body, j, self.log), 202))
        self._post("/api/bench", lambda body, **_: _json(api.bench_start(body, j, self.log), 202))

    def _download(self, job_id: str, query: dict[str, str]) -> Response:
        fmt = "csv" if query.get("format") == "csv" else "jsonl"
        stream, ctype, name = api.batch_download(self.jobs.get(job_id), fmt)
        return 200, {"Content-Type": ctype, "Content-Disposition": f'attachment; filename="{name}"'}, stream

    # -- dispatch -------------------------------------------------------------------------------

    def handle(self, method: str, target: str, host: str, read_body: Callable[[], bytes]) -> Response:
        if self.loopback_only and host.rsplit(":", 1)[0].strip("[]") not in LOOPBACK:
            return _error(421, "this server only answers to localhost")
        parts = urlsplit(target)
        path = unquote(parts.path)
        query = dict(parse_qsl(parts.query))
        try:
            if path.startswith("/api/"):
                routes = self.get_routes if method == "GET" else self.post_routes if method == "POST" else []
                for pattern, fn in routes:
                    m = pattern.match(path)
                    if m:
                        body: dict[str, Any] = {}
                        if method == "POST":
                            raw = read_body()
                            if raw.strip():
                                try:
                                    parsed = orjson.loads(raw)
                                except orjson.JSONDecodeError as exc:
                                    raise ApiError(400, f"the request body is not valid JSON: {exc}") from exc
                                if not isinstance(parsed, dict):
                                    raise ApiError(400, "the request body must be a JSON object")
                                body = parsed
                        return fn(body=body, query=query, **m.groupdict())
                return _error(404 if method in ("GET", "POST") else 405, "no such endpoint")
            if method != "GET":
                return _error(405, "method not allowed")
            return self._static(path)
        except ApiError as err:
            return _error(err.status, err.message, err.field)
        except InputError as err:
            return _error(422, err.message, err.field)
        except IsobarError as err:
            return _error(422, str(err))
        except Exception:
            self.log.write(traceback.format_exc())
            return _error(500, "the server could not complete this request; see its log")

    def _static(self, path: str) -> Response:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if STATIC.resolve() not in target.parents or not target.is_file():
            if "." not in Path(rel).name:  # client-side routes fall back to the app shell
                target = STATIC / "index.html"
            else:
                return _error(404, "not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
            ctype += "; charset=utf-8"
        return 200, {"Content-Type": ctype, "Cache-Control": "no-cache"}, target.read_bytes()


def _json(data: Any, status: int = 200) -> Response:
    return status, {"Content-Type": "application/json", "Cache-Control": "no-store"}, orjson.dumps(data)


def _text(text: str) -> Response:
    return 200, {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}, text.encode()


def _error(status: int, message: str, field: str = "") -> Response:
    payload = {"error": {"message": message, "field": field}}
    return status, {"Content-Type": "application/json", "Cache-Control": "no-store"}, orjson.dumps(payload)


def make_handler(app: Dashboard) -> type[BaseHTTPRequestHandler]:
    """Build a request handler class bound to one Dashboard."""

    class Handler(BaseHTTPRequestHandler):
        server_version = f"Isobar/{__version__}"
        protocol_version = "HTTP/1.0"

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ApiError(413, f"the request is larger than {MAX_BODY // (1024 * 1024)} MB")
            return self.rfile.read(length) if length else b""

        def _respond(self, method: str) -> None:
            status, headers, body = app.handle(
                method, self.path, self.headers.get("Host", ""), self._read_body
            )
            self.send_response(status)
            for k, v in {**SECURITY_HEADERS, **headers}.items():
                self.send_header(k, v)
            if isinstance(body, bytes):
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(body)
            else:
                self.end_headers()
                for chunk in body:
                    self.wfile.write(chunk)

        def do_GET(self) -> None:
            self._respond("GET")

        def do_POST(self) -> None:
            self._respond("POST")

        def log_message(self, format: str, *args: Any) -> None:
            if os.environ.get("ISOBAR_ACCESS_LOG"):
                sys.stderr.write(f"{self.address_string()} {format % args}\n")

    return Handler


def make_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create the server without starting it (used by tests)."""
    app = Dashboard(loopback_only=host in LOOPBACK)
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.daemon_threads = True
    return server


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> int:
    """Run the dashboard until interrupted."""
    server = make_server(host, port)
    shown = "localhost" if host in ("0.0.0.0", "::") else host
    url = f"http://{shown}:{server.server_address[1]}/"
    print(f"Isobar dashboard {__version__} at {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0
