"""A small HTTP client for the registry server. The command line and the Claude tools both use it, so neither
ever opens the database: the server is the only thing that decides a claim.

Configuration comes from the environment:
  ONEKNOCK_URL       where the server is (default http://127.0.0.1:8787)
  ONEKNOCK_TOKEN     your operator token, when the server requires tokens
  ONEKNOCK_OPERATOR  your name, for a local server in open mode
"""
from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlparse

DEFAULT_URL = "http://127.0.0.1:8787"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
NOBODY = "Without the registry nobody can be claimed, so don't contact anyone."
REFUSALS = {"taken", "already_contacted", "possible_match", "do_not_contact", "not_yours", "already_sent", "too_late",
            "not_contacted"}


class ClientError(RuntimeError):
    status: int | None = None       # the HTTP status, when the registry itself said no


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: the token would go wherever it points, and a claim would arrive as a GET."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ClientError(f"the address in ONEKNOCK_URL answered with a redirect to {newurl[:200]!r}. Set "
                          f"ONEKNOCK_URL to the registry's own address. {NOBODY}")


class Client:
    def __init__(self, url: str | None = None, token: str | None = None, operator: str | None = None,
                 timeout: float = 30):
        self.url = (url or os.environ.get("ONEKNOCK_URL") or DEFAULT_URL).strip().rstrip("/")
        self.token = (token or os.environ.get("ONEKNOCK_TOKEN") or "").strip() or None
        self.operator = (operator or os.environ.get("ONEKNOCK_OPERATOR") or "").strip() or None
        self.timeout = timeout
        try:
            u = urlparse(self.url)
            u.port
        except ValueError:
            raise ClientError("ONEKNOCK_URL is not an address this can read") from None
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ClientError("ONEKNOCK_URL must start with http:// or https://")
        for page in ("/app", "/mcp"):           # the dashboard's or the Claude connector's address, pasted whole
            if self.url.endswith(page):
                self.url = self.url[:-len(page)]
        local = u.hostname in LOOPBACK
        if self.token and u.scheme == "http" and not local:
            raise ClientError("refusing to send a token over plain http to another machine; use an https URL")
        # what goes into a header: never echoed back in an error, because one of them is a secret
        if self.token and not (self.token.isascii() and self.token.isprintable() and " " not in self.token):
            raise ClientError("ONEKNOCK_TOKEN has a space, a line break or another stray character in it. "
                              "It is one word that starts with ok_; copy it again.")
        if self.operator and not (self.operator.isascii() and self.operator.isprintable()):
            raise ClientError("ONEKNOCK_OPERATOR must be 1 to 40 plain letters, digits, spaces, dots, dashes or "
                              "underscores (no accents)")
        # A proxy from the environment is for the outside world. The registry on this machine is asked directly.
        self._open = urllib.request.build_opener(_NoRedirects, *([urllib.request.ProxyHandler({})] if local else [])).open

    def _call(self, method: str, path: str, body: dict | None = None, want: str | None = None) -> dict:
        """One request. `want` is the field a real answer must have ("outcome" for a claim): anything else, even
        well-formed JSON, did not come from a registry and must not be read as a yes."""
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.operator:
            headers["X-OneKnock-Operator"] = self.operator
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        strange = ClientError(f"the answer from {self.url} is not a OneKnock registry's. Check ONEKNOCK_URL. {NOBODY}")
        try:
            try:
                with self._open(req, timeout=self.timeout) as r:
                    status, raw, kind = r.status, r.read(), r.headers.get("Content-Type") or ""
            except urllib.error.HTTPError as e:
                status, raw, kind = e.code, e.read(), ""
        except ClientError:
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise ClientError(f"can't reach the registry at {self.url}: {getattr(e, 'reason', e) or type(e).__name__}. "
                              f"{NOBODY}") from None
        if want == "csv" and status == 200:
            if not kind.startswith("text/csv"):
                raise strange
            return {"csv": raw.decode("utf-8-sig", errors="replace")}
        try:
            out = json.loads(raw)
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise strange if status == 200 else ClientError(f"the registry at {self.url} answered {status}. {NOBODY}")
        refusal = want == "outcome" and (out.get("outcome") == "not_found" if status == 404 else
                                         status == 409 and out.get("outcome") in REFUSALS)
        if status == 200 or refusal:        # a refusal (taken, not_yours, not_found...) is an answer, not a failure
            person, matches = out.get("person"), out.get("matches")
            if (want and not isinstance(out.get(want), (str, list, dict)) or not isinstance(person, (dict, type(None)))
                    or not isinstance(matches, (list, type(None))) or any(not isinstance(m, dict) for m in matches or ())):
                raise strange
            return out
        if isinstance(out.get("outcome"), str):     # "granted" under a 404: no registry says that
            raise strange
        said = out.get("error") if isinstance(out.get("error"), str) else f"the registry answered {status}"
        if status == 401:           # said in the words of whoever set this up: which variable, and where its value comes from
            said += (". The token in ONEKNOCK_TOKEN was refused: it is wrong, or it was revoked" if self.token else
                     ". This registry has sign-in: on its dashboard open People and agents, create a token, and set "
                     "ONEKNOCK_TOKEN to it" if said.startswith("sign in") else
                     ". This registry needs a token: set ONEKNOCK_TOKEN" if "token" in said else
                     ". Set ONEKNOCK_OPERATOR to your name")
        e = ClientError(said)
        e.status = status
        raise e

    def health(self) -> dict:
        return self._call("GET", "/api/health", want="name")

    def me(self) -> dict:
        return self._call("GET", "/api/me", want="operator")

    def check(self, identifiers: dict) -> dict:
        return self._call("POST", "/api/check", {"identifiers": identifiers}, "verdict")

    def claim(self, identifiers: dict, channel: str, label: str | None = None, override_weak: bool = False,
              ttl_hours: float | None = None, same_as: int | None = None) -> dict:
        body = {"identifiers": identifiers, "channel": channel, "label": label, "override_weak": override_weak,
                "same_as": same_as}
        if ttl_hours is not None:
            body["ttl_hours"] = ttl_hours
        return self._call("POST", "/api/claim", body, "outcome")

    def sent(self, person_id: int | None = None, identifiers: dict | None = None, channel: str | None = None,
             note: str | None = None) -> dict:
        return self._call("POST", "/api/sent", {"person_id": person_id, "identifiers": identifiers,
                                                "channel": channel, "note": note}, "outcome")

    def release(self, person_id: int | None = None, identifiers: dict | None = None) -> dict:
        return self._call("POST", "/api/release", {"person_id": person_id, "identifiers": identifiers}, "outcome")

    def reply(self, reply: str, person_id: int | None = None, identifiers: dict | None = None) -> dict:
        return self._call("POST", "/api/reply", {"reply": reply, "person_id": person_id, "identifiers": identifiers},
                          "outcome")

    def suppress(self, person_id: int | None = None, identifiers: dict | None = None) -> dict:
        return self._call("POST", "/api/suppress", {"person_id": person_id, "identifiers": identifiers}, "outcome")

    def people(self, **filters) -> list[dict]:
        return self.page(**filters)["people"]

    def page(self, **filters) -> dict:
        """One page of the list, newest first (`limit`, `offset`), and `total`, how many there are in all. Asked for
        in the request's body: what is searched for can be somebody's address, and an address in a URL ends up in
        logs."""
        asked = {k: v for k, v in filters.items() if v}
        try:
            return self._call("POST", "/api/people", asked, "people")
        except ClientError as e:
            if e.status != 404:
                raise
        # a server from before this request existed: ask it the old way
        return self._call("GET", "/api/people" + ("?" + urlencode(asked) if asked else ""), want="people")

    def stats(self) -> dict:
        return self._call("GET", "/api/stats", want="states")

    def export(self) -> str:
        """The whole list as CSV text: record numbers, labels, masked hints, who holds whom and since when."""
        return self._call("GET", "/api/export", want="csv")["csv"]

    def undo_import(self, import_id: int) -> dict:
        return self._call("POST", "/api/import/undo", {"import_id": import_id}, "outcome")

    def imports(self) -> list[dict]:
        """Your own imports that can still be taken back."""
        return self._call("GET", "/api/imports", want="imports")["imports"]

    def import_rows(self, rows: list[dict], apply: bool = False) -> dict:
        return self._call("POST", "/api/import", {"rows": rows, "apply": apply}, "rows")
