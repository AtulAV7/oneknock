"""The HTTP server, as two laptops would use it: separate clients, one registry. Loopback only, synthetic people."""
import http.client
import json
import threading
from collections import Counter
from urllib.parse import urlparse

import pytest

from oneknock.client import Client, ClientError
from oneknock.registry import Registry
from oneknock.server import make_server


def _raw(base, method, path, body=None, headers=None):
    u = urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data, dict(r.getheaders())


def test_two_clients_one_registry(served):
    base, _ = served
    alice, abhi = Client(base, operator="alice"), Client(base, operator="bob")
    assert alice.health()["auth"] == "open"
    got = alice.claim({"email": "asha.rao@example.org", "linkedin": "in/asha-rao-12ab"}, "email", label="Asha Rao")
    assert got["outcome"] == "granted"
    assert abhi.check({"linkedin": "https://linkedin.com/in/asha-rao-12ab"})["verdict"] == "taken"
    assert abhi.claim({"linkedin": "in/asha-rao-12ab"}, "linkedin")["outcome"] == "taken"
    assert abhi.sent(got["person"]["person_id"])["outcome"] == "not_yours"
    assert alice.sent(got["person"]["person_id"], note="batch-01")["outcome"] == "recorded"
    assert [p["state"] for p in abhi.people(q="Asha")] == ["sent"]
    assert alice.stats()["owners"] == {"alice": {"claimed": 0, "sent": 1}}


def test_simultaneous_claims_over_http_exactly_one_grant(served):
    base, reg = served
    n = 24
    gate, out, lock = threading.Barrier(n), [], threading.Lock()

    def go(i):
        c = Client(base, operator=f"laptop{i}")
        gate.wait()
        r = c.claim({"x": "@asha_builds"} if i % 2 else {"x": "https://x.com/Asha_Builds"}, "x")
        with lock:
            out.append(r["outcome"])
    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert Counter(out) == {"granted": 1, "taken": n - 1}
    assert reg.stats()["states"]["claimed"] == 1


def test_open_mode_needs_a_name_and_json(served):
    base, _ = served
    assert _raw(base, "GET", "/api/people")[0] == 401
    assert _raw(base, "POST", "/api/claim", {"identifiers": {"x": "@a"}, "channel": "x"},
                {"X-OneKnock-Operator": "alice", "Content-Type": "text/plain"})[0] == 415
    code, data, _ = _raw(base, "POST", "/api/claim", {"identifiers": {}, "channel": "x"},
                         {"X-OneKnock-Operator": "alice", "Content-Type": "application/json"})
    assert code == 400 and "identifier" in json.loads(data)["error"]
    assert _raw(base, "GET", "/api/nope", headers={"X-OneKnock-Operator": "alice"})[0] == 404


def test_requests_from_another_site_or_host_name_are_refused(served):
    base, _ = served
    h = {"X-OneKnock-Operator": "alice", "Content-Type": "application/json"}
    assert _raw(base, "GET", "/api/stats", headers={**h, "Host": "evil.example"})[0] == 403
    assert _raw(base, "POST", "/api/check", {"identifiers": {"x": "@a"}},
                {**h, "Origin": "https://evil.example"})[0] == 403


def test_the_dashboard_and_logo_are_served_with_a_strict_policy(served):
    base, _ = served
    code, html, headers = _raw(base, "GET", "/")
    assert code == 200 and b"OneKnock" in html
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    code, svg, headers = _raw(base, "GET", "/logo.svg")
    assert code == 200 and svg.lstrip().startswith(b"<svg") and headers["Content-Type"] == "image/svg+xml"
    assert _raw(base, "GET", "/../registry.py")[0] == 404


@pytest.fixture
def token_server(tmp_path):
    reg = Registry(tmp_path / "t.db")
    tokens = {"alice": reg.add_operator("alice"), "bob": reg.add_operator("bob")}   # throwaway, temp db
    httpd = make_server(reg, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", tokens
    httpd.shutdown()
    httpd.server_close()


def test_token_mode_the_token_decides_who_you_are(token_server):
    base, tokens = token_server
    assert Client(base).health()["auth"] == "token"
    with pytest.raises(ClientError, match="token"):
        Client(base, operator="alice").stats()                       # a name alone no longer counts
    with pytest.raises(ClientError, match="token"):
        Client(base, token="ok_guess").stats()
    liar = Client(base, token=tokens["bob"], operator="alice")   # claims to be alice; the token says otherwise
    assert liar.me() == {"operator": "bob"}
    assert Client(base, token=tokens["alice"]).claim({"x": "@asha_builds"}, "x")["outcome"] == "granted"
    assert liar.claim({"x": "@asha_builds"}, "x")["outcome"] == "taken"


def test_the_server_refuses_to_be_exposed_unsafely(tmp_path):
    reg = Registry(tmp_path / "e.db")
    with pytest.raises(SystemExit, match="no operators"):
        make_server(reg, "0.0.0.0", 0)
    reg.add_operator("alice")
    with pytest.raises(SystemExit, match="plain HTTP"):
        make_server(reg, "0.0.0.0", 0)


def test_the_client_will_not_send_a_token_in_the_clear():
    with pytest.raises(ClientError, match="https"):
        Client("http://registry.example", token="ok_x")


def test_import_over_http_previews_by_default(served):
    base, reg = served
    c = Client(base, operator="alice")
    rows = [{"identifiers": {"email": "asha.rao@example.org"}, "owner": "alice", "channel": "email",
             "sent_at": "2026-12-01"}]
    assert c.import_rows(rows)["summary"] == {"imported": 1} and reg.stats()["people"] == 0
    assert c.import_rows(rows, apply=True)["applied"] is True and reg.stats()["states"]["sent"] == 1


def test_an_unreachable_registry_says_contact_nobody():
    with pytest.raises(ClientError, match="don't contact anyone"):
        Client("http://127.0.0.1:9", operator="alice", timeout=2).claim({"x": "@a"}, "x")
