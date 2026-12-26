"""The one authoritative server. The dashboard, the command line and the Claude tools are all clients of this API,
so every claim from every laptop is decided in one place.

Two modes:

- open (no operators registered): loopback only, for trying it on one machine. You say who you are in an
  `X-OneKnock-Operator` header. The server refuses to listen on anything but loopback in this mode.
- token (at least one operator registered with `oneknock operator add`): every API call needs
  `Authorization: Bearer <token>`, and the token alone decides who you are; the name header is not read.
  Listening beyond loopback additionally needs --behind-tls, because this server speaks plain HTTP and expects a
  TLS proxy or a private network in front.

A server meant for more than one machine is started with --shared (implied by listening beyond loopback). A
shared server never runs in open mode: it won't start without operators, and if they are all removed later it
answers 503 instead of falling back to trusting a name. As a second line, open mode refuses any request that
arrived through a proxy, so a loopback trial server put behind a reverse proxy by mistake stays closed.
"""
from __future__ import annotations

import ipaddress
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .mcp_server import handle as mcp_handle
from .registry import DEFAULT_TTL_HOURS, Invalid, Registry, clean_owner

WEB = Path(__file__).parent / "web"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"), "/logo.svg": ("logo.svg", "image/svg+xml"),
          "/favicon.svg": ("logo.svg", "image/svg+xml")}
MAX_BODY = 2 * 1024 * 1024
PROXY_HEADERS = ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded", "Via", "X-Real-IP")
REFUSALS = {"taken", "already_contacted", "possible_match", "do_not_contact", "not_yours", "already_sent"}
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Direct:
    """What the MCP tools need from a client, answered in this process for one authenticated operator."""

    def __init__(self, reg: Registry, me: str):
        self.reg, self.operator = reg, me

    def me(self):
        return {"operator": self.operator}

    def check(self, ids):
        return self.reg.check(ids, viewer=self.operator)

    def claim(self, ids, channel, label=None, override_weak=False, ttl_hours=None, same_as=None):
        return self.reg.claim(self.operator, ids, channel, label, override_weak, ttl_hours or DEFAULT_TTL_HOURS, same_as)

    def sent(self, person_id=None, ids=None, channel=None, note=None):
        return self.reg.sent(self.operator, person_id, ids, channel, note)

    def release(self, person_id=None, ids=None):
        return self.reg.release(self.operator, person_id, ids)

    def suppress(self, person_id=None, ids=None):
        return self.reg.suppress(self.operator, person_id, ids)

    def people(self, **filters):
        return self.reg.people(**filters)


class Http(Exception):
    def __init__(self, code: int, message: str):
        self.code, self.message = code, message


class Handler(BaseHTTPRequestHandler):
    server_version = "OneKnock/" + __version__
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if self.server.verbose:
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    # ---- helpers

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _guard(self):
        """Loopback mode only: refuse requests a hostile web page could make the browser send (DNS rebinding,
        cross-site form posts). Behind a proxy the proxy's host name is not ours to know, and tokens do the work."""
        if self.server.shared:
            return
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if not is_loopback(host):
            raise Http(403, "this server only answers to localhost")
        origin = self.headers.get("Origin")
        if origin and not is_loopback(urlparse(origin).hostname or ""):
            raise Http(403, "cross-site requests are refused")

    def _operator(self) -> str:
        reg: Registry = self.server.registry
        if self.server.token_mode():
            auth = self.headers.get("Authorization") or ""
            name = reg.authenticate(auth[7:].strip()) if auth.lower().startswith("bearer ") else None
            if not name:
                raise Http(401, "a valid operator token is required")
            return name
        if self.server.shared:            # never fall back to a name anybody could type
            raise Http(503, "this shared server has no operators registered; add one on the server")
        if any(self.headers.get(h) for h in PROXY_HEADERS):
            raise Http(403, "open mode only serves this machine directly, not through a proxy; "
                            "register operators and start the server with --shared")
        try:
            return clean_owner(self.headers.get("X-OneKnock-Operator") or "")
        except Invalid:
            raise Http(401, "say who you are: set the X-OneKnock-Operator header") from None

    def _body(self) -> dict:
        if "json" not in (self.headers.get("Content-Type") or ""):
            raise Http(415, "send JSON")
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise Http(413, "too large")
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise Http(400, "not JSON") from None
        if not isinstance(data, dict):
            raise Http(400, "send a JSON object")
        return data

    def _run(self, fn):
        try:
            self._guard()
            fn()
        except Http as e:
            self._json(e.code, {"error": e.message})
        except Invalid as e:
            self._json(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:   # noqa: BLE001  never leak a traceback to a client
            sys.stderr.write(f"oneknock: {type(e).__name__}: {e}\n")
            self._json(500, {"error": "internal error"})

    # ---- routes

    def do_GET(self):
        self._run(self._get)

    do_HEAD = do_GET

    def do_POST(self):
        self._run(self._post)

    def _get(self):
        u = urlparse(self.path)
        reg: Registry = self.server.registry
        if u.path in STATIC:
            name, ctype = STATIC[u.path]
            return self._send(200, (WEB / name).read_bytes(), ctype, {"Content-Security-Policy": CSP})
        if u.path == "/api/health":       # no auth: tells a client which mode it is talking to, nothing else
            return self._json(200, {"ok": True, "name": "oneknock", "version": __version__,
                                    "auth": "token" if self.server.token_mode() else "open"})
        if u.path == "/mcp":              # the spec's answer from a server that never pushes a stream
            return self._send(405, b"", "application/json", {"Allow": "POST"})
        if not u.path.startswith("/api/"):
            raise Http(404, "not found")
        me = self._operator()
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/me":
            return self._json(200, {"operator": me})
        if u.path == "/api/people":
            return self._json(200, {"people": reg.people(q.get("state") or None, q.get("owner") or None,
                                                         q.get("q") or None, int(q.get("limit") or 200))})
        if u.path == "/api/stats":
            return self._json(200, reg.stats())
        if u.path == "/api/events":
            return self._json(200, {"events": reg.events(int(q.get("limit") or 50))})
        raise Http(404, "not found")

    def _post(self):
        path = urlparse(self.path).path
        reg: Registry = self.server.registry
        me = self._operator()
        b = self._body()
        if path == "/mcp":                # MCP Streamable HTTP, without sessions: one JSON answer per message
            reply = mcp_handle(lambda: Direct(reg, me), b)
            return self._send(202, b"", "application/json") if reply is None else self._json(200, reply)
        if path == "/api/check":
            return self._json(200, reg.check(b.get("identifiers") or {}, viewer=me))
        if path == "/api/claim":
            out = reg.claim(me, b.get("identifiers") or {}, b.get("channel") or "", b.get("label"),
                            bool(b.get("override_weak")), float(b.get("ttl_hours") or DEFAULT_TTL_HOURS),
                            b.get("same_as"))
        elif path == "/api/sent":
            out = reg.sent(me, b.get("person_id"), b.get("identifiers"), b.get("channel"), b.get("note"))
        elif path == "/api/release":
            out = reg.release(me, b.get("person_id"), b.get("identifiers"))
        elif path == "/api/suppress":
            out = reg.suppress(me, b.get("person_id"), b.get("identifiers"))
        elif path == "/api/import":
            rows = b.get("rows")
            if not isinstance(rows, list) or len(rows) > 5000:
                raise Http(400, "rows must be a list of at most 5000")
            if self.server.token_mode():      # history is imported by the operator it belongs to, as proven
                for r in rows:                # by their token: a row can't name somebody else as its owner
                    if isinstance(r, dict) and (r.get("owner") or me) != me:
                        r["owner"] = ""
                        r["_reason"] = f"you are signed in as {me}; you can only import your own history"
                    elif isinstance(r, dict):
                        r["owner"] = me
            return self._json(200, reg.import_rows(me, rows, apply=b.get("apply") is True))
        else:
            raise Http(404, "not found")
        code = 404 if out["outcome"] == "not_found" else 409 if out["outcome"] in REFUSALS else 200
        self._json(code, out)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def token_mode(self) -> bool:
        return bool(self.registry.operators())


def make_server(registry: Registry, host: str = "127.0.0.1", port: int = 8787, behind_tls: bool = False,
                verbose: bool = False, shared: bool = False) -> Server:
    loopback = is_loopback(host)
    shared = shared or not loopback
    if shared and not registry.operators():
        raise SystemExit("Refusing to start a shared server with no operators registered: anyone who could reach "
                         "it could claim as anyone. Add operators first (oneknock operator add NAME).")
    if not loopback:
        if not registry.operators():
            raise SystemExit("Refusing to listen beyond this machine with no operators registered: anyone who could "
                             "reach it could claim as anyone. Add operators first (oneknock operator add NAME).")
        if not behind_tls:
            raise SystemExit("Refusing to listen beyond this machine over plain HTTP: tokens would cross the network "
                             "in the clear. Put a TLS proxy or a private network in front and pass --behind-tls.")
    httpd = Server((host, port), Handler)
    httpd.registry, httpd.loopback, httpd.verbose, httpd.shared = registry, loopback, verbose, shared
    return httpd
