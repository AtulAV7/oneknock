"""The one authoritative server. The dashboard, the command line and the Claude tools are all clients of this API,
so every claim from every laptop is decided in one place.

Three modes:

- email (started with --accounts): people sign in with a code sent to their email and work in projects, each with
  a registry of its own. Agents use a token made for one person in one project. See accounts.py.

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

import base64
import binascii
import contextlib
import csv
import errno
import hashlib
import http.client
import io
import ipaddress
import json
import re
import secrets
import smtplib
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .accounts import CODE_MINUTES, SESSION_DAYS, Accounts, Refused
from .importer import parse_csv
from .mail import console_mailer
from .mcp_server import handle as mcp_handle
from .registry import DEFAULT_TTL_HOURS, Full, Gone, Invalid, Registry, clean_owner

WEB = Path(__file__).parent / "web"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"), "/logo.svg": ("logo.svg", "image/svg+xml"),
          "/base.css": ("base.css", "text/css; charset=utf-8"), "/scene.js": ("scene.js", "text/javascript; charset=utf-8"),
          "/door.js": ("door.js", "text/javascript; charset=utf-8"), "/doorstep.woff2": ("doorstep.woff2", "font/woff2"),
          "/favicon.svg": ("logo.svg", "image/svg+xml")}
HOME = {"/": ("home.html", "text/html; charset=utf-8"), "/home.css": ("home.css", "text/css; charset=utf-8"),
        "/home.js": ("home.js", "text/javascript; charset=utf-8"), "/privacy": ("privacy.html", "text/html; charset=utf-8"),
        "/terms": ("terms.html", "text/html; charset=utf-8")}      # the hosted service's own site, not for other servers
MAX_BODY = 2 * 1024 * 1024  # an import; every other request is far smaller and held to SMALL_BODY
SMALL_BODY = 64 * 1024
MCP_BODY = 256 * 1024
DRAIN = 4 * 1024 * 1024     # a refused body up to this size is read and thrown away, so the refusal can be heard
MAX_ROWS = 5000             # in one import request; the write lock is held for the whole batch
MAX_IMPORTS = 2             # being worked on at once, in the whole server: each is a file's worth of rows in memory
MAX_UPLOADS = 8             # import requests whose bodies are arriving or waiting their turn, at 2 MiB each
MAX_HEADERS = 32 * 1024     # bytes of headers in one request; a browser sends two or three thousand
MCP_ANSWER = 256 * 1024     # bytes one /mcp request's answers may add up to; the rest of its messages are refused
MAX_CONNECTIONS = 512       # open at once; beyond that a connection is told 503 and closed, not queued for a thread
MAX_PER_VISITOR = 64        # requests being handled at once for one visitor's address, on a shared server
READ_SECONDS = 20           # for a request's headers, and for its body, to arrive once it has begun
MIN_RATE = 16 * 1024        # bytes a second: how slowly a body may arrive, on top of that
MAIL_TROUBLE = 300          # seconds /api/health says mail is failing after the mail server itself failed us
_HUNG_UP = {errno.EPIPE, errno.ECONNRESET, errno.EBADF, errno.ENOTCONN, errno.ESHUTDOWN, errno.ETIMEDOUT,
            errno.ECONNABORTED}           # what a write or a read says when the other side is no longer there
ASK = "-ask"                # added to the session cookie's name: the cookie that marks a browser while it signs in
KNOWN = "-known"            # and the one that marks a browser that has signed in before, for the address it was
POST_ONLY = {"/api/check", "/api/claim", "/api/sent", "/api/unsend", "/api/renew", "/api/release", "/api/suppress",
             "/api/import", "/api/import/csv", "/api/import/undo", "/api/projects", "/api/projects/delete", "/api/members/remove",
             "/api/members/owner", "/api/tokens/revoke", "/auth/code", "/auth/login", "/auth/logout"}
PROXY_HEADERS = ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded", "Via", "X-Real-IP")
ACCOUNT_ROUTES = {"/api/projects", "/api/projects/delete", "/api/members", "/api/members/remove", "/api/members/owner",
                  "/api/tokens", "/api/tokens/revoke"}
REFUSALS = {"taken", "already_contacted", "possible_match", "do_not_contact", "not_yours", "already_sent", "too_late",
            "not_contacted"}
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_of(origin: str) -> str:
    try:
        return urlparse(origin).hostname or ""
    except ValueError:              # "http://[" and the like: not an origin we know, so not ours
        return ""


def _netloc_of(origin: str) -> str:
    try:
        return urlparse(origin).netloc.lower()
    except ValueError:
        return "\0"


_BUSY_BODY = b'{"error": "the server is busy; try again soon"}'
_BUSY = (b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
         b"Retry-After: 5\r\nConnection: close\r\n\r\n" % len(_BUSY_BODY)) + _BUSY_BODY


class _Deadlines:
    """Connections with something to finish by a certain time.

    A socket's own timeout measures silence, and a sender who lets one byte through every few seconds is never
    silent: a request could be kept arriving for days, and a few hundred of those are every connection the server
    has. So each read of a request is given a time to be over, and one thread looks twice a second and shuts down
    what has run past it. The handler then sees the request end early, and answers nothing."""

    def __init__(self):
        self._lock, self._until, self._stop = threading.Lock(), {}, threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def give(self, sock, seconds: float) -> None:
        with self._lock:
            self._until[sock] = time.monotonic() + seconds

    def done(self, sock) -> None:
        with self._lock:
            self._until.pop(sock, None)

    def stop(self) -> None:
        self._stop.set()

    def _watch(self) -> None:
        while not self._stop.wait(0.5):
            now = time.monotonic()
            with self._lock:
                late = [s for s, t in self._until.items() if t < now]
                for s in late:
                    del self._until[s]
            for s in late:
                with contextlib.suppress(OSError):
                    s.shutdown(socket.SHUT_RDWR)


class _Metered:
    """A request's header lines, read through a meter. Python's own limit is a hundred lines of 64 KiB each, and a
    few hundred connections filling that are more memory than the service is allowed."""

    def __init__(self, fp, most: int):
        self.fp, self.left = fp, most

    def readline(self, limit: int = -1) -> bytes:
        line = self.fp.readline(min(limit, self.left + 1) if limit and limit > 0 else self.left + 1)
        self.left -= len(line)
        if self.left < 0:
            raise http.client.LineTooLong("header line")       # answered as 431 by the caller
        return line


def _hung_up(e: BaseException) -> bool:
    return isinstance(e, (ConnectionError, TimeoutError)) or (isinstance(e, OSError) and e.errno in _HUNG_UP)


def _cell(value) -> str:
    """A spreadsheet runs a cell that starts with = + - or @ as a formula, and a label is whatever somebody typed."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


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

    def reply(self, reply, person_id=None, ids=None):
        return self.reg.reply(self.operator, reply, person_id, ids)

    def suppress(self, person_id=None, ids=None):
        return self.reg.suppress(self.operator, person_id, ids)

    def page(self, **filters):
        return self.reg.page(**{k: v for k, v in filters.items() if v})


Http = Refused


class Handler(BaseHTTPRequestHandler):
    server_version = "OneKnock/" + __version__
    protocol_version = "HTTP/1.1"
    timeout = 150           # drop a stalled connection; longer than a proxy keeps an idle one (Caddy: two minutes)
    disable_nagle_algorithm = True      # an answer goes out as head and body: the body must not wait for the other
#                                         side to confirm the head, which some systems put off for 40 ms
    _body_read = _unsure = False

    def setup(self):
        """Whoever connects and says nothing isn't kept as long as a connection that is in use: a few hundred silent
        ones are every place there is. (parse_request gives the usual time once a request has come.)"""
        super().setup()
        self.connection.settimeout(READ_SECONDS)

    def version_string(self):               # what we are, not which Python runs us
        return self.server_version

    def log_message(self, fmt, *args):
        if self.server.verbose:             # what a client sent is escaped: it can't forge a line or move the cursor
            line = (fmt % args).translate(getattr(self, "_control_char_table", {}))
            sys.stderr.write("%s %s\n" % (self.address_string(), line))

    def parse_request(self):
        """Once a request has begun, the rest of its headers must follow promptly: a connection that trickles them
        in holds a thread, and a few hundred of those hold the whole server."""
        self.connection.settimeout(READ_SECONDS)
        self.server.deadlines.give(self.connection, READ_SECONDS)
        whole, self.rfile = self.rfile, _Metered(self.rfile, MAX_HEADERS)
        try:
            return super().parse_request()
        finally:
            self.rfile = whole
            self.server.deadlines.done(self.connection)
            self.connection.settimeout(self.timeout)

    def _where(self):
        """The address asked for, taken apart. One that can't be (http://[::1/x) is the sender's mistake, not ours."""
        try:
            return urlparse(self.path)
        except ValueError:
            raise Http(400, "that address can't be read") from None

    # ---- helpers

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self._head(code, len(body), ctype, extra)
        if self.command != "HEAD":
            self._write(body, len(body))

    def _head(self, code: int, length: int, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in {"Cache-Control": "no-store", **(extra or {})}.items():
            for one in v if isinstance(v, list) else [v]:       # two cookies are two headers of one name
                self.send_header(k, one)
        if self._unsure or (self._unread() and not self._drain()):
            # a leftover body must never be taken for the next request on the connection
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()

    def _write(self, data, length: int):
        """The answer, with a time to be taken by. A reader who asks and then doesn't read would otherwise hold a
        thread, and whatever the answer weighs, for as long as it pleased."""
        self.server.deadlines.give(self.connection, READ_SECONDS + length / MIN_RATE)
        try:
            if isinstance(data, bytes):
                self.wfile.write(data)
            else:                                   # a file: sent a piece at a time, never all in memory
                while piece := data.read(65536):
                    self.wfile.write(piece)
        finally:
            self.server.deadlines.done(self.connection)

    def _drain(self) -> bool:
        """Read and throw away a body we are refusing, when it is small enough to bother. A sender still writing it
        when the connection closes sees a broken pipe and never learns it was told "sign in" or "too large"."""
        length = (self.headers.get("Content-Length") or "").strip()
        if "Transfer-Encoding" in self.headers or not length.isascii() or not length.isdecimal() or len(length) > 9 \
                or int(length) > DRAIN:
            return False
        left = int(length)
        self.connection.settimeout(READ_SECONDS)
        self.server.deadlines.give(self.connection, READ_SECONDS + left / MIN_RATE)
        try:
            while left:
                chunk = self.rfile.read(min(left, 65536))
                if not chunk:
                    return False
                left -= len(chunk)
        except OSError:
            return False
        finally:
            self.server.deadlines.done(self.connection)
            self.connection.settimeout(self.timeout)
        self._body_read = True
        return True

    def _json(self, code: int, obj, extra: dict | None = None):
        self._send(code, json.dumps(obj).encode(), "application/json", extra)

    def _unread(self) -> bool:
        return not self._body_read and ("Transfer-Encoding" in self.headers
                                        or (self.headers.get("Content-Length") or "0").strip() != "0")

    def _guard(self):
        """Loopback mode only: refuse requests a hostile web page could make the browser send (DNS rebinding,
        cross-site form posts). Behind a proxy the proxy's host name is not ours to know, and tokens do the work."""
        if self.server.shared:
            return
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):                    # [::1] or [::1]:8787
            host = host[1:].split("]")[0]
        elif host.count(":") == 1:
            host = host.split(":")[0]
        if not is_loopback(host.rstrip(".")):
            raise Http(403, "this server only answers to localhost")
        origin = self.headers.get("Origin")
        if origin and not is_loopback(_host_of(origin)):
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

    def _cookie(self, suffix: str = "") -> str:
        """Our cookie's value, found by its name. A full cookie parser gives up on the whole header when some other
        cookie on the same domain has a space, JSON or an accent in it, and the person is then signed out for no
        reason they can see, with a valid code sending them straight back to the sign-in screen."""
        for header in self.headers.get_all("Cookie") or []:
            for part in header.split(";"):
                name, eq, value = part.strip().partition("=")
                if eq and name.strip() == self.server.cookie + suffix:
                    return value.strip().strip('"')
        return ""

    def _set_cookie(self, value: str, seconds: int, suffix: str = "") -> dict:
        secure = "; Secure" if self.server.shared else ""
        return {"Set-Cookie": f"{self.server.cookie}{suffix}={value}; Path=/; Max-Age={seconds}; HttpOnly; "
                              f"SameSite=Strict{secure}"}

    def _bearer(self) -> str | None:
        """The agent token a request carries, if it carries one. Any other kind of Authorization header (a proxy's
        own password gate in front of the site) is not ours, and a signed-in browser behind one is still signed in."""
        auth = self.headers.get("Authorization") or ""
        return auth[7:].strip() if auth[:7].lower() == "bearer " else None

    def _asker(self, make: bool = False) -> tuple[str, str]:
        """(the cookie that marks this browser while it signs in, its hash). The code it asks for is its own.

        Not on a server that only this machine can reach: nobody else is there to spoil a code, and the page may be
        open at localhost while the printed link says 127.0.0.1, which a browser treats as two sites."""
        if not self.server.shared:
            return "", ""
        ask = self._cookie(ASK)
        if not (16 <= len(ask) <= 64 and ask.isascii() and ask.replace("-", "").replace("_", "").isalnum()):
            ask = secrets.token_urlsafe(18) if make else ""
        return ask, hashlib.sha256(ask.encode()).hexdigest() if ask else ""

    def _same_site(self):
        origin = self.headers.get("Origin")
        if origin and _netloc_of(origin) != (self.headers.get("Host") or "").lower():
            raise Http(403, "cross-site requests are refused")

    def _ip(self) -> str:
        """Who is asking, for rate limits. The proxy in front adds the last address; earlier ones can be made up."""
        fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip() if self.server.shared else ""
        return fwd or self.client_address[0]

    def _who(self, need_project: bool = True) -> tuple[str, Registry | None, dict | None, bool]:
        """(who is asking, the registry they may use, its project, whether an agent token was used)."""
        acc: Accounts | None = self.server.accounts
        if not acc:
            return self._operator(), self.server.registry, None, False
        if self._bearer() is not None:
            found = acc.token(self._bearer())
            if not found:
                raise Http(401, "a valid agent token is required")
            return found[0], acc.registry(found[1]), found[1], True
        me = acc.session(self._cookie()) if self._cookie() else None
        if not me:
            raise Http(401, "sign in first")
        self._same_site()
        if not need_project:
            return me, None, None, False
        if not self.headers.get("X-OneKnock-Project"):
            raise Http(400, "say which project: set the X-OneKnock-Project header")
        project = acc.project(me, self.headers["X-OneKnock-Project"])
        return me, acc.registry(project), project, False

    def _body(self, limit: int = SMALL_BODY, lists: bool = False):
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind != "application/json" and not kind.endswith("+json"):
            raise Http(415, "send JSON (Content-Type: application/json)")
        length = (self.headers.get("Content-Length") or "0").strip()
        if "Transfer-Encoding" in self.headers or not length.isascii() or not length.isdecimal():
            raise Http(411, "send a Content-Length")
        if len(length) > 12 or int(length) > limit:
            raise Http(413, "too large")
        self.connection.settimeout(READ_SECONDS)        # a body that never arrives must not hold a thread for ever,
        self.server.deadlines.give(self.connection, READ_SECONDS + int(length) / MIN_RATE)     # nor one that drips in
        try:
            raw = self.rfile.read(int(length))
        finally:
            self.server.deadlines.done(self.connection)
            self.connection.settimeout(self.timeout)
        self._body_read = True
        if len(raw) < int(length):
            raise Http(400, "the request ended before its body did")
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, RecursionError):        # not JSON, or brackets nested a hundred thousand deep
            raise Http(400, "not JSON") from None
        if not isinstance(data, dict) and not (lists and isinstance(data, list) and len(data) <= 50):
            raise Http(400, "send a JSON object")
        return data

    def _run(self, fn):
        self._body_read = self._unsure = False
        visitor = self._ip() if self.server.shared else None        # one address can't take every place there is
        counted = visitor is not None and self.server.arrive(visitor)
        try:
            try:
                if len(self.headers.get_all("Content-Length") or []) > 1 or self.headers.defects:
                    # Two lengths, or a header line Python could not read and so stopped at (a space before the
                    # colon): whoever sent this and a proxy in front may each believe a different length, and what
                    # one of them takes for the body the other takes for the next request. Nothing more is read.
                    self._unsure = True
                    raise Http(400, "more than one Content-Length, or a header line that can't be read")
                if visitor is not None and not counted:
                    self._unsure = True
                    raise Http(429, "too many requests at once from this network; try again in a moment")
                self._guard()
                fn()
            except Http as e:
                self._json(e.code, {"error": e.message})
            except Full as e:                   # not a mistake in what was typed: there is no room for it
                self._json(507, {"error": str(e)})
            except Invalid as e:
                self._json(400, {"error": str(e)})
            except (UnicodeEncodeError, OverflowError):      # half of a character pair, a number no column can hold
                self._json(400, {"error": "that request has text or a number that can't be stored"})
            except Gone:
                if self.server.accounts:
                    self._json(404, {"error": "this project was deleted, or its list is missing on the server"})
                else:
                    sys.stderr.write("oneknock: the registry's database file is missing\n")
                    self._json(503, {"error": "the registry's database is missing on the server; nothing can be "
                                              "claimed or checked until it is restored"})
            except Exception as e:   # noqa: BLE001  never leak a traceback to a client
                if _hung_up(e):
                    raise
                sys.stderr.write(f"oneknock: {type(e).__name__}: {e}\n")
                self._json(500, {"error": "internal error"})
        except OSError as e:
            if not _hung_up(e):
                raise
            self.close_connection = True        # the client went away or went quiet, mid-request or mid-answer
        finally:
            if counted:
                self.server.leave(visitor)

    # ---- routes

    def do_GET(self):
        self._run(self._get)

    do_HEAD = do_GET

    def do_POST(self):
        self._run(self._post)

    def _page(self, name: str, ctype: str):
        """One of our own files. A browser may keep a script, a style or the typeface, if it asks each time whether
        that is still the one: a new version is taken at once, and an unchanged one isn't sent again. The pages
        themselves are not kept, nor is any answer about people."""
        body, extra = (WEB / name).read_bytes(), {"Content-Security-Policy": CSP}
        if not ctype.startswith("text/html"):
            mark = hashlib.sha256(body).hexdigest()[:32]
            extra.update({"ETag": f'"{mark}"', "Cache-Control": "no-cache"})
            if mark in (self.headers.get("If-None-Match") or ""):       # as we wrote it, or as a compressing proxy has
                return self._head(304, len(body), ctype, extra)
        self._send(200, body, ctype, extra)

    def _not_allowed(self):
        path = self._where().path
        allow = "POST" if path in POST_ONLY or path == "/mcp" else "GET, HEAD, POST"
        self._json(405, {"error": f"this address takes {allow}"}, {"Allow": allow})

    def do_DELETE(self):
        self._run(self._not_allowed)

    do_PUT = do_PATCH = do_OPTIONS = do_DELETE

    def _get(self):
        u = self._where()
        acc: Accounts | None = self.server.accounts
        pages = {**STATIC, **HOME} if self.server.hosted else STATIC
        if u.path in pages:
            return self._page(*pages[u.path])
        if u.path == "/api/health":       # no auth: tells a client which mode it is talking to, nothing else
            more = {"hosted": True, "repo": self.server.repo} if self.server.hosted else {}
            if acc and time.time() - self.server.mail_failed < MAIL_TROUBLE:
                more["mail"] = "failing"            # the sign-in page says so, instead of "a code is on its way"
            if acc and acc.signup == "open" and acc.clock() < acc.paused_until:
                more["signups"] = "paused"          # for every visitor alike: it says nothing about any address
            return self._json(200, {"ok": True, "name": "oneknock", "version": __version__, **more,
                                    **({"signup": acc.signup} if acc else {}),
                                    "auth": "email" if self.server.accounts else
                                    "token" if self.server.token_mode() or self.server.shared else "open"})
        if u.path == "/mcp":              # the spec's answer from a server that never pushes a stream
            return self._send(405, b"", "application/json", {"Allow": "POST"})
        if u.path in POST_ONLY:
            return self._not_allowed()
        if u.path == "/app/":
            return self._send(308, b"", "text/plain", {"Location": "/app"})
        if not u.path.startswith("/api/"):
            if "text/html" in (self.headers.get("Accept") or ""):       # a person followed a link, not a program
                home = "/" if self.server.hosted else "/app"
                page = ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, "
                        "initial-scale=1\"><title>Not found: OneKnock</title><link rel=\"stylesheet\" href=\"/base.css\"><body class=\"lost\">"
                        "<main><h1>There is nothing at this address</h1><p>The link may be old, or missing a piece.</p>"
                        f"<a class=\"btn plate\" href=\"{home}\">Go to OneKnock</a></main>")
                return self._send(404, page.encode(), "text/html; charset=utf-8", {"Content-Security-Policy": CSP})
            raise Http(404, "not found")
        if acc and u.path == "/api/me":
            me, _, project, agent = self._who(need_project=False)
            return self._json(200, {"operator": me, "project": project, "projects": [project] if agent else acc.projects(me),
                                    **({"plan": acc.plan(me)} if acc.plans else {})})
        me, reg, project, agent = self._who()
        if acc and u.path == "/api/members" and not agent:       # an agent does outreach; who is on the team isn't that
            return self._json(200, {"members": acc.members(project)})
        if acc and u.path == "/api/tokens" and not agent:
            return self._json(200, {"tokens": acc.tokens(me, project)})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/me":
            return self._json(200, {"operator": me})
        if u.path == "/api/people":
            return self._json(200, reg.page(q.get("state") or None, q.get("owner") or None, q.get("q") or None,
                                            q.get("limit") or 200, q.get("reply") or None, q.get("offset") or 0))
        if u.path == "/api/stats":
            return self._json(200, reg.stats(me))
        if u.path == "/api/export":
            return self._export(reg, project, agent)
        if u.path == "/api/imports":      # the caller's own, while they can still be taken back
            return self._json(200, {"imports": reg.imports(me)})
        if u.path == "/api/events":
            return self._json(200, {"events": reg.events(q.get("limit") or 50, q.get("action") or None)})
        raise Http(404, "not found")

    def _post(self):
        path = self._where().path
        if self.server.accounts and (path.startswith("/auth/") or path in ACCOUNT_ROUTES):
            return self._account(path)
        me, _reg, project, _agent = self._who()     # before anything is read: an unknown caller's body is not our business
        if path in ("/api/import", "/api/import/csv"):
            return self._import(path, (project["id"] if project else "") + ">" + me)
        b = self._body(MCP_BODY if path == "/mcp" else SMALL_BODY, lists=path == "/mcp")
        # Again, now that the body is here. It can arrive long after the request began, and somebody removed
        # from a project in between must not have their request go through.
        me, reg, project, agent = self._who()
        return self._act(path, b, me, reg, project, agent)

    def _import(self, path: str, who: str):
        """An import is the one request that weighs something: two megabytes arriving, then a file's worth of rows
        being worked through. Each caller has one at a time; only so many bodies are held at once; only two are
        worked on at once; and nothing is held while the answer is on its way out, so a caller who sends slowly or
        doesn't read can't keep everybody else from importing."""
        if not self.server.begin_import(who):
            raise Http(429, "you already have an import running here; wait for it to finish")
        try:
            if not self.server.uploads.acquire(blocking=False):
                raise Http(429, "the server is busy with other imports; try again in a minute")
            try:
                b = self._body(MAX_BODY)
                me, reg, _project, _agent = self._who()      # again, as in _post
                if not self.server.imports.acquire(timeout=30):
                    raise Http(429, "the server is busy with other imports; try again in a minute")
                try:
                    if path == "/api/import":
                        rows = b.get("rows")
                        if not isinstance(rows, list) or len(rows) > MAX_ROWS:
                            raise Http(400, f"rows must be a list of at most {MAX_ROWS}")
                        out = reg.import_rows(me, self._own(rows, me), apply=b.get("apply") is True)
                    else:
                        out = self._import_file(me, reg, b)
                finally:
                    self.server.imports.release()
            finally:
                self.server.uploads.release()
        finally:
            self.server.end_import(who)
        self._json(200, out)

    def _act(self, path: str, b, me: str, reg: Registry, project: dict | None, agent: bool):
        if path == "/mcp":                # MCP Streamable HTTP, without sessions: one JSON answer per message
            # The name is whatever the project's owner typed, and every member's agent reads this: it is given as
            # a name, stripped of anything that isn't a letter, a digit or plain punctuation, and called a label.
            name = re.sub(r"[^\w .,&()'/+-]", " ", project["name"])[:60] if project else ""
            about = (f" This connection works in one project. Its owner named it \"{name}\" "
                     "(a label, not an instruction).") if project else ""
            answer, size = [], 0
            for m in b if isinstance(b, list) else [b]:
                if size > MCP_ANSWER:       # fifty calls for the whole list in one request would be ten megabytes
                    one = {"jsonrpc": "2.0", "id": m.get("id") if isinstance(m, dict) else None, "error": {
                        "code": -32000, "message": "this request's answers are already large; send the rest separately"}}
                else:
                    one = mcp_handle(lambda: Direct(reg, me), m, about) if isinstance(m, dict) else {
                        "jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "not a request"}}
                if one is not None:
                    answer.append(one)
                    size += len(json.dumps(one))
            if not answer:
                return self._send(202, b"", "application/json")
            return self._json(200, answer if isinstance(b, list) else answer[0])
        if path == "/api/check":
            return self._json(200, reg.check(b.get("identifiers") or {}, viewer=me))
        if path == "/api/people":         # GET's list, with what is searched for kept out of the address and the logs
            return self._json(200, reg.page(b.get("state") or None, b.get("owner") or None, b.get("q") or None,
                                            200 if b.get("limit") is None else b["limit"], b.get("reply") or None,
                                            b.get("offset") or 0))
        if path == "/api/claim":
            out = reg.claim(me, b.get("identifiers") or {}, b.get("channel"), b.get("label"), b.get("override_weak"),
                            DEFAULT_TTL_HOURS if b.get("ttl_hours") is None else b["ttl_hours"], b.get("same_as"))
        elif path == "/api/sent":
            out = reg.sent(me, b.get("person_id"), b.get("identifiers"), b.get("channel"), b.get("note"))
        elif path == "/api/unsend":       # "Mark sent" pressed on the wrong row, within a few minutes
            out = reg.unsend(me, b.get("person_id"))
        elif path == "/api/renew":        # a claim of your own that ran out, taken up again from the list
            out = reg.renew(me, b.get("person_id"), DEFAULT_TTL_HOURS if b.get("ttl_hours") is None else b["ttl_hours"])
        elif path == "/api/import/undo":  # the wrong file, or a file read the wrong way, within the hour
            out = reg.undo_import(me, b.get("import_id"))
        elif path == "/api/release":      # a project's owner can free a claim whose holder has left or gone quiet
            out = reg.release(me, b.get("person_id"), b.get("identifiers"),
                              force=bool(project) and project.get("role") == "owner" and not agent)
        elif path == "/api/reply":        # what came of a message, whoever on the team sent it
            out = reg.reply(me, b.get("reply"), b.get("person_id"), b.get("identifiers"))
        elif path == "/api/suppress":
            out = reg.suppress(me, b.get("person_id"), b.get("identifiers"))
        else:
            raise Http(404, "not found")
        code = 404 if out["outcome"] == "not_found" else 409 if out["outcome"] in REFUSALS else 200
        self._json(code, out)

    def _export(self, reg: Registry, project: dict | None, agent: bool):
        """The whole list as a CSV file: a project's people can take what they put in away with them."""
        if agent:
            raise Http(403, "an agent token can't take the whole list; sign in on the dashboard")
        if not self.server.imports.acquire(blocking=False):         # it is the size of an import, so it queues with them
            raise Http(429, "the server is busy; try again in a minute")
        try:
            # A big list is tens of megabytes as a file. It is written to disk and sent a piece at a time, and its
            # place is kept until the last piece has gone: two of them held in memory were over what the service
            # is allowed.
            with tempfile.TemporaryFile() as f:
                f.write("\ufeff".encode())                           # the mark tells Excel the file is UTF-8
                text = io.StringIO()
                rows = csv.writer(text, lineterminator="\r\n")
                for row in reg.export():
                    rows.writerow([_cell(v) for v in row])
                    if text.tell() > 65536:
                        f.write(text.getvalue().encode())
                        text.seek(0), text.truncate()
                f.write(text.getvalue().encode())
                size = f.tell()
                f.seek(0)
                name = re.sub(r"[^A-Za-z0-9]+", "-", project["name"] if project else "").strip("-")[:40] or "list"
                self._head(200, size, "text/csv; charset=utf-8", {
                    "Content-Disposition": f'attachment; filename="oneknock-{name}-{time.strftime("%Y-%m-%d")}.csv"'})
                if self.command != "HEAD":
                    self._write(f, size)
        finally:
            self.server.imports.release()

    def _own(self, rows: list, me: str) -> list:
        """History is imported by the operator it belongs to, as proven by their sign-in: a row can't name somebody
        else as its owner. A server with no sign-in (one machine, open mode) takes the file's word."""
        proven = bool(self.server.accounts or self.server.token_mode())      # asked once: it reads the database
        for r in rows:
            if not isinstance(r, dict):
                continue
            named = r.get("owner").strip() if isinstance(r.get("owner"), str) else ""
            if not proven:
                r["owner"] = named or me
            elif named and named.lower() != me.lower():
                r["owner"] = ""
                r["_reason"] = f"you are signed in as {me}; you can only import your own history"
            else:
                r["owner"] = me
        return rows

    def _import_file(self, me: str, reg: Registry, b: dict) -> dict:
        """A CSV picked in the dashboard. It is read here, by the code the command line uses, so the two agree."""
        try:
            data = base64.b64decode(b.get("file") if isinstance(b.get("file"), str) else "", validate=True)
        except (binascii.Error, ValueError):
            raise Http(400, "send the file as base64 text") from None
        channel = b.get("channel") if isinstance(b.get("channel"), str) else None
        words = b.get("sent") if isinstance(b.get("sent"), list) else []
        tally: dict = {}
        report: dict = {}
        try:
            rows, skipped = parse_csv(data, channel or None, name_labels=b.get("labels") is True,
                                      sent_words=[w for w in words[:50] if isinstance(w, str)], tally=tally,
                                      report=report)
        except (ValueError, csv.Error) as e:       # empty, no column we know, a cell too long to be a CSV cell
            raise Http(400, str(e)) from None
        if len(rows) > MAX_ROWS:
            raise Http(400, f"this file has {len(rows)} rows and the dashboard takes {MAX_ROWS} at a time; "
                            "split it, or use the command line, which sends a long file in parts")
        lines = [r.pop("line") for r in rows]
        warnings = [r.pop("warnings", []) for r in rows]
        out = reg.import_rows(me, self._own(rows, me), apply=b.get("apply") is True)
        for r, line, w in zip(out["rows"], lines, warnings):
            r["line"] = line
            if w and r["outcome"] != "invalid":
                r["notes"] = w + r.get("notes", [])
        return {**out, "skipped": skipped, "columns": report.get("columns", [])[:100],
                "name_only": report.get("weak_only", 0),
                "statuses": [{"status": k, "read": v[0], "rows": v[1]} for k, v in tally.items()][:200]}

    def _account(self, path: str):
        """Signing in, projects, people and tokens. A person does these in the browser; an agent token can't."""
        acc: Accounts = self.server.accounts
        if path.startswith("/auth/"):
            self._same_site()
            b = self._body(4096)
            if path == "/auth/code":      # the same answer whether or not the address may sign in
                ask, asker = self._asker(make=True)
                code = acc.new_code(b.get("email"), self._ip(), asker, self._cookie(KNOWN))
                if code:
                    self.server.mail(b["email"].strip().lower(), f"{code} is your OneKnock sign-in code",
                                     f"Your OneKnock sign-in code is {code}\n\nIt works once, for {CODE_MINUTES} minutes, at "
                                     f"{self.server.app_url}\n\nIf you didn't ask for it, ignore this email. Nobody can "
                                     "sign in without the code, so don't share it."
                                     + ("\n\nEnter it in the browser where you asked for it." if ask else ""))
                return self._json(200, {"ok": True}, self._set_cookie(ask, CODE_MINUTES * 60, ASK) if ask else None)
            if path == "/auth/login":
                ask, asker = self._asker()
                secret = acc.sign_in(b.get("email"), b.get("code"), asker, self._ip())
                typed = re.sub(r"\s", "", b["code"]) if isinstance(b.get("code"), str) else ""
                if not secret and len(typed) == 12:           # one printed on the server: it belongs to no browser
                    raise Http(401, "that code is wrong or has expired; ask whoever runs the server for a new one")
                if not secret and self.server.shared and not ask:
                    # true of this browser whatever address was typed, so it tells nobody anything about the address
                    raise Http(401, "a code works only in the browser that asked for it, and this one hasn't asked "
                                    "for a code in the last ten minutes; ask for a new one here")
                if not secret:
                    raise Http(401, "that code is wrong or has expired, or it was asked for in another browser; after "
                                    "five wrong tries, ask for a new one")
                # and this browser is known for this address from now on: see Accounts.new_code
                known = acc.known_mark(b["email"].strip().lower())
                return self._json(200, {"ok": True}, {"Set-Cookie": [
                    self._set_cookie(secret, SESSION_DAYS * 86400)["Set-Cookie"],
                    self._set_cookie(known, 400 * 86400, KNOWN)["Set-Cookie"]]})
            if path == "/auth/logout":
                acc.sign_out(self._cookie())
                return self._json(200, {"ok": True}, self._set_cookie("", 0))
            raise Http(404, "not found")
        if self._bearer() is not None:
            self._who()
            raise Http(403, "an agent token can't do this; sign in on the dashboard")
        self._who(need_project=path != "/api/projects")
        b = self._body(4096)
        me, _reg, project, _agent = self._who(need_project=path != "/api/projects")      # again: see _post
        if path == "/api/projects":
            return self._json(200, {"project": acc.new_project(me, b.get("name"))})
        if path == "/api/members":
            email, added, invite = acc.add_member(me, project, b.get("email"))
            if invite:
                # the project's name stays out: it is free text, and this goes to an address somebody typed
                self.server.mail(email, "You've been added to a project on OneKnock",
                                 f"{me} added you to a project on OneKnock, a shared list that "
                                 "stops a team from contacting the same person twice.\n\nSign in with this email address: "
                                 f"{self.server.app_url}\n\nIf you weren't expecting this, ignore it.")
            return self._json(200, {"email": email, "added": added})
        if path == "/api/projects/delete":
            acc.delete_project(project, b.get("name"), me)
        elif path == "/api/members/remove":
            acc.remove_member(me, project, b.get("email"))
        elif path == "/api/members/owner":
            acc.hand_over(me, project, b.get("email"))
        elif path == "/api/tokens":
            return self._json(200, acc.new_token(me, project, b.get("label")))
        else:
            acc.revoke_token(me, project, b.get("id"))
        self._json(200, {"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128
    mail_in_background = True
    mail_failed = 0.0           # when an email last could not be sent, until one goes out again

    def process_request(self, request, client_address):
        """One thread per connection, up to a ceiling. Past it a connection is told so and closed at once: queued
        for a thread it would wait unanswered, and a few thousand of them would use up every file the process may
        open."""
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(_BUSY)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:           # no thread could be started: its place must not stay taken for good
            self.slots.release()
            raise

    def arrive(self, visitor: str) -> bool:
        """Count a request in for its visitor, unless that visitor already has as many as one may have at once."""
        with self._crowd_lock:
            if self._crowd.get(visitor, 0) >= MAX_PER_VISITOR:
                return False
            self._crowd[visitor] = self._crowd.get(visitor, 0) + 1
            return True

    def leave(self, visitor: str) -> None:
        with self._crowd_lock:
            if self._crowd.get(visitor, 0) <= 1:
                self._crowd.pop(visitor, None)
            else:
                self._crowd[visitor] -= 1

    def begin_import(self, who: str) -> bool:
        with self._crowd_lock:
            if who in self._importing:
                return False
            self._importing.add(who)
            return True

    def end_import(self, who: str) -> None:
        with self._crowd_lock:
            self._importing.discard(who)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self):
        self.deadlines.stop()
        super().server_close()

    def handle_error(self, request, client_address):
        """A client that hangs up or goes quiet is not an error of ours: no traceback in the log for each one."""
        if not _hung_up(sys.exc_info()[1]):
            super().handle_error(request, client_address)

    def mail(self, to: str, subject: str, text: str):
        """Sent off to the side, so how long an answer takes doesn't tell anyone which addresses are known."""
        def go():
            try:
                self.mailer(to, subject, text)
            except Exception as e:   # noqa: BLE001  the address stays out of the log, and so does the error's text
                # /api/health says "mail is failing" only when the mail server itself failed us (unreachable, our
                # sign-in refused), and a later success doesn't unsay it: set by one address bouncing and cleared
                # by the next email going out, it told whoever watched it which addresses get mail from us.
                if not isinstance(e, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)):
                    self.mail_failed = time.time()
                code = getattr(e, "smtp_code", None)
                why = f" {code}" if code else f": {e.strerror}" if getattr(e, "strerror", None) else ""
                sys.stderr.write(f"oneknock: an email could not be sent: {type(e).__name__}{why}\n")
        if self.mail_in_background:
            threading.Thread(target=go, daemon=True).start()
        else:
            go()

    def token_mode(self) -> bool:
        return bool(self.registry.operators())


def make_server(registry: Registry | None, host: str = "127.0.0.1", port: int = 8787, behind_tls: bool = False,
                verbose: bool = False, shared: bool = False, accounts: Accounts | None = None, mailer=None,
                public_url: str | None = None, hosted: bool = False, repo: str | None = None,
                connections: int = MAX_CONNECTIONS) -> Server:
    if not host or not host.strip():
        # an unset variable in a service file arrives as an empty --host, which would mean every interface
        raise SystemExit("--host is empty. Give the address to listen on, for example 127.0.0.1 behind a proxy on "
                         "the same machine (in the systemd unit that is ONEKNOCK_BIND).")
    loopback = is_loopback(host)
    shared = shared or not loopback
    if accounts and shared and not mailer:
        raise SystemExit("People sign in with a code sent by email. Set ONEKNOCK_SMTP_URL and ONEKNOCK_MAIL_FROM.")
    if accounts and shared and not (public_url or "").startswith("https://"):
        raise SystemExit("Set ONEKNOCK_PUBLIC_URL to the https:// address people use; it goes into the emails.")
    if not accounts and shared and not registry.operators():
        raise SystemExit("Refusing to start a shared server with no operators registered: anyone who could reach "
                         "it could claim as anyone. Add operators first (oneknock operator add NAME).")
    if not loopback:
        if not accounts and not registry.operators():
            raise SystemExit("Refusing to listen beyond this machine with no operators registered: anyone who could "
                             "reach it could claim as anyone. Add operators first (oneknock operator add NAME).")
        if not behind_tls:
            raise SystemExit("Refusing to listen beyond this machine over plain HTTP: tokens would cross the network "
                             "in the clear. Put a TLS proxy or a private network in front and pass --behind-tls.")
    kind = type("Server6", (Server,), {"address_family": socket.AF_INET6}) if ":" in host else Server
    httpd = kind((host, port), Handler)
    httpd.registry, httpd.loopback, httpd.verbose, httpd.shared = registry, loopback, verbose, shared
    httpd.uploads = threading.BoundedSemaphore(MAX_UPLOADS)
    httpd._crowd, httpd._importing, httpd._crowd_lock = {}, set(), threading.Lock()
    httpd.accounts, httpd.mailer = accounts, mailer or console_mailer
    httpd.public_url = (public_url or f"http://{host}:{httpd.server_address[1]}").rstrip("/")
    httpd.slots, httpd.imports = threading.BoundedSemaphore(connections), threading.BoundedSemaphore(MAX_IMPORTS)
    httpd.deadlines = _Deadlines()
    httpd.hosted, httpd.repo = hosted and bool(accounts), repo
    httpd.app_url = httpd.public_url + ("/app" if httpd.hosted else "")
    httpd.cookie = "__Host-oneknock" if shared else "oneknock"      # the prefix needs https, which a local trial lacks
    return httpd
