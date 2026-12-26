"""A small HTTP client for the registry server. The command line and the Claude tools both use it, so neither
ever opens the database: the server is the only thing that decides a claim.

Configuration comes from the environment:
  ONEKNOCK_URL       where the server is (default http://127.0.0.1:8787)
  ONEKNOCK_TOKEN     your operator token, when the server requires tokens
  ONEKNOCK_OPERATOR  your name, for a local server in open mode
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlparse

DEFAULT_URL = "http://127.0.0.1:8787"


class ClientError(RuntimeError):
    pass


class Client:
    def __init__(self, url: str | None = None, token: str | None = None, operator: str | None = None,
                 timeout: float = 30):
        self.url = (url or os.environ.get("ONEKNOCK_URL") or DEFAULT_URL).rstrip("/")
        self.token = token or os.environ.get("ONEKNOCK_TOKEN") or None
        self.operator = operator or os.environ.get("ONEKNOCK_OPERATOR") or None
        self.timeout = timeout
        u = urlparse(self.url)
        if u.scheme not in ("http", "https"):
            raise ClientError("ONEKNOCK_URL must start with http:// or https://")
        if self.token and u.scheme == "http" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ClientError("refusing to send a token over plain http to another machine; use an https URL")

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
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
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                out = json.loads(e.read())
            except ValueError:
                raise ClientError(f"the registry answered {e.code}") from None
            if "outcome" in out:          # a refusal (taken, not_yours...) is an answer, not a failure
                return out
            raise ClientError(out.get("error") or f"the registry answered {e.code}") from None
        except (urllib.error.URLError, OSError) as e:
            raise ClientError(f"can't reach the registry at {self.url}: {getattr(e, 'reason', e)}. "
                              "Without it nobody can be claimed, so don't contact anyone.") from None

    def health(self) -> dict:
        return self._call("GET", "/api/health")

    def me(self) -> dict:
        return self._call("GET", "/api/me")

    def check(self, identifiers: dict) -> dict:
        return self._call("POST", "/api/check", {"identifiers": identifiers})

    def claim(self, identifiers: dict, channel: str, label: str | None = None, override_weak: bool = False,
              ttl_hours: float | None = None, same_as: int | None = None) -> dict:
        body = {"identifiers": identifiers, "channel": channel, "label": label, "override_weak": override_weak,
                "same_as": same_as}
        if ttl_hours is not None:
            body["ttl_hours"] = ttl_hours
        return self._call("POST", "/api/claim", body)

    def sent(self, person_id: int | None = None, identifiers: dict | None = None, channel: str | None = None,
             note: str | None = None) -> dict:
        return self._call("POST", "/api/sent", {"person_id": person_id, "identifiers": identifiers,
                                                "channel": channel, "note": note})

    def release(self, person_id: int | None = None, identifiers: dict | None = None) -> dict:
        return self._call("POST", "/api/release", {"person_id": person_id, "identifiers": identifiers})

    def suppress(self, person_id: int | None = None, identifiers: dict | None = None) -> dict:
        return self._call("POST", "/api/suppress", {"person_id": person_id, "identifiers": identifiers})

    def people(self, **filters) -> list[dict]:
        qs = urlencode({k: v for k, v in filters.items() if v})
        return self._call("GET", "/api/people" + ("?" + qs if qs else ""))["people"]

    def stats(self) -> dict:
        return self._call("GET", "/api/stats")

    def import_rows(self, rows: list[dict], apply: bool = False) -> dict:
        return self._call("POST", "/api/import", {"rows": rows, "apply": apply})
