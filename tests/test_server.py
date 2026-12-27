"""The HTTP server, as two laptops would use it: separate clients, one registry. Loopback only, synthetic people."""
import http.client
import json
import re
import shutil
import threading
from collections import Counter
from urllib.parse import urlparse

import pytest

from oneknock import server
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
    return r.status, data, _headers(r)


def _headers(r) -> dict:
    """A response's headers. Of several with one name (two cookies) the first is the one under that name, and all
    of them are under the name with an "s" added."""
    out = {}
    for k, v in r.getheaders():
        out.setdefault(k, v)
        out.setdefault(k + "s", []).append(v)
    return out


def test_two_clients_one_registry(served):
    base, _ = served
    alice, abhi = Client(base, operator="alice"), Client(base, operator="bob")
    assert alice.health()["auth"] == "open"
    got = alice.claim({"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example"}, "email", label="Asha Rao")
    assert got["outcome"] == "granted"
    assert abhi.check({"linkedin": "https://linkedin.com/in/asha-rao-example"})["verdict"] == "taken"
    assert abhi.claim({"linkedin": "in/asha-rao-example"}, "linkedin")["outcome"] == "taken"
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
        r = c.claim({"x": "@example_asha"} if i % 2 else {"x": "https://x.com/Example_Asha"}, "x")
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


KIND = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "svg": "image/svg+xml", "woff2": "font/woff2"}


def loaded_by(base, page) -> set[str]:
    """What a browser asks for to show this page: its scripts, styles and icons, and the typeface its styles name.
    Each must be there, as the kind of file it is. A page may hold no script or style of its own, nor use another
    site's: the policy it is sent with has the browser drop them without a word."""
    todo, got = [page], set()
    while todo:
        path = todo.pop()
        code, data, headers = _raw(base, "GET", path)
        assert code == 200, f"{page} needs {path}"
        assert path == page or headers["Content-Type"] == KIND[path.rpartition(".")[2]], path
        got.add(path)
        if path == page:
            text = re.sub(r"<!--.*?-->", "", data.decode(), flags=re.S)
            assert not re.search(r"<style|\sstyle=|\son[a-z]+=|<script(?![^>]*\ssrc=)|javascript:", text), path
            wants = re.findall(r'<(?:link|script|img)\b[^>]*?\s(?:href|src)="([^"]*)"', text)
        elif path.endswith(".css"):
            wants = re.findall(r"""url\(["']?([^"')]+)""", re.sub(r'url\("data:[^"]*"\)', "", data.decode()))
        else:
            continue
        assert all(re.fullmatch(r"/[a-z0-9]+\.[a-z0-9]+", w) for w in wants), (path, wants)      # ours, and by its whole address
        todo += [w for w in wants if w not in got]
    return got


def test_everything_the_dashboard_loads_is_there_and_allowed_by_its_own_policy(served):
    base, _ = served
    assert loaded_by(base, "/app") == loaded_by(base, "/") - {"/"} | {"/app"}
    assert loaded_by(base, "/") == {"/", "/base.css", "/style.css", "/doorstep.woff2", "/door.js", "/scene.js", "/app.js",
                                    "/favicon.svg"}


def test_browsers_keep_scripts_and_styles_and_ask_whether_they_have_changed(served, tmp_path, monkeypatch):
    base, _ = served
    tags = {}
    for path in ("/door.js", "/style.css", "/doorstep.woff2", "/favicon.svg"):
        code, data, headers = _raw(base, "GET", path)
        tags[path] = tag = headers["ETag"]
        assert code == 200 and data and headers["Cache-Controls"] == ["no-cache"]
        code, data, headers = _raw(base, "GET", path, headers={"If-None-Match": tag})
        assert (code, data, headers["ETag"], headers["Cache-Controls"]) == (304, b"", tag, ["no-cache"])
        # A proxy that compresses adds its own mark to the tag, and a browser may hold more than one
        for asked in (f'"{tag[1:-1]}-gzip"', f"W/{tag}", f'"another", {tag}'):
            assert _raw(base, "GET", path, headers={"If-None-Match": asked})[0] == 304, asked
        assert _raw(base, "GET", path, headers={"If-None-Match": '"another"'})[0] == 200
    # several on one connection: the empty answer must not be mistaken for the start of the next one
    u = urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    for _ in range(3):
        c.request("GET", "/door.js", headers={"If-None-Match": tags["/door.js"]})
        r = c.getresponse()
        assert (r.status, r.read()) == (304, b"")
        c.request("GET", "/api/health")
        r = c.getresponse()
        assert r.status == 200 and json.loads(r.read())["ok"]
    c.close()
    # a new version is taken at once
    web = tmp_path / "web"
    shutil.copytree(server.WEB, web)
    (web / "door.js").write_text("// the next version")
    monkeypatch.setattr(server, "WEB", web)
    code, data, headers = _raw(base, "GET", "/door.js", headers={"If-None-Match": tags["/door.js"]})
    assert (code, data) == (200, b"// the next version") and headers["ETag"] != tags["/door.js"]
    # pages and answers are never kept: they are about whoever is signed in
    for path in ("/", "/app", "/api/health", "/nothing-here"):
        assert _raw(base, "GET", path)[2]["Cache-Controls"] == ["no-store"], path


def test_the_totals_say_how_many_are_yours(served):
    base, _ = served
    for who, n in (("alice", 3), ("bob", 1)):
        for i in range(n):
            assert Client(base, operator=who).claim({"email": f"{who}.{i}@example.org"}, "email")["outcome"] == "granted"
    assert [Client(base, operator=w).stats()["mine"] for w in ("alice", "bob", "carol")] == [3, 1, 0]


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
    assert Client(base, token=tokens["alice"]).claim({"x": "@example_asha"}, "x")["outcome"] == "granted"
    assert liar.claim({"x": "@example_asha"}, "x")["outcome"] == "taken"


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


# ---- a shared server never relies on a name somebody typed

def test_token_mode_ignores_the_name_header_for_every_write(token_server):
    base, tokens = token_server
    h = {"Authorization": "Bearer " + tokens["bob"], "X-OneKnock-Operator": "alice",
         "Content-Type": "application/json"}
    code, data, _ = _raw(base, "POST", "/api/claim", {"identifiers": {"x": "@example_gita"}, "channel": "x"}, h)
    person = json.loads(data)["person"]
    assert code == 200 and person["owner"] == "bob"                    # not alice, whatever the header says
    alice = Client(base, token=tokens["alice"])
    assert alice.sent(person["person_id"])["outcome"] == "not_yours"
    assert alice.release(person["person_id"])["outcome"] == "not_yours"
    # no token, only a name: nothing works, reads included
    for method, path, body in (("GET", "/api/people", None), ("GET", "/api/stats", None), ("GET", "/api/me", None),
                               ("POST", "/api/check", {"identifiers": {"x": "@example_gita"}}),
                               ("POST", "/api/suppress", {"person_id": person["person_id"]})):
        assert _raw(base, method, path, body, {"X-OneKnock-Operator": "bob",
                                               "Content-Type": "application/json"})[0] == 401


def test_token_mode_history_can_only_be_imported_by_its_owner(token_server):
    base, tokens = token_server
    bob = Client(base, token=tokens["bob"])
    rows = [{"identifiers": {"email": "asha.rao@example.org"}, "owner": "alice", "channel": "email"},
            {"identifiers": {"email": "ben.okoro@example.org"}, "owner": "bob", "channel": "email"},
            {"identifiers": {"email": "chen.wei@example.org"}, "channel": "email"}]
    out = bob.import_rows(rows, apply=True)
    assert [r["outcome"] for r in out["rows"]] == ["invalid", "imported", "imported"]
    assert "only import your own history" in out["rows"][0]["reason"]
    assert bob.stats()["owners"] == {"bob": {"claimed": 0, "sent": 2}}


def test_a_shared_server_never_falls_back_to_open_mode(tmp_path):
    reg = Registry(tmp_path / "s.db")
    with pytest.raises(SystemExit, match="no operators"):
        make_server(reg, "127.0.0.1", 0, shared=True)                  # e.g. loopback behind a reverse proxy
    token = reg.add_operator("alice")
    httpd = make_server(reg, "127.0.0.1", 0, shared=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert Client(base, token=token).me() == {"operator": "alice"}
        # as a proxy would forward it: a public host name and forwarding headers are fine with a token
        assert _raw(base, "GET", "/api/me", headers={"Authorization": "Bearer " + token, "Host": "knock.example",
                                                     "X-Forwarded-For": "203.0.113.9"})[0] == 200
        reg.remove_operator("alice")                                   # every operator removed while running
        code, data, _ = _raw(base, "GET", "/api/me", headers={"X-OneKnock-Operator": "alice"})
        assert code == 503 and "no operators" in json.loads(data)["error"]
        assert _raw(base, "POST", "/api/claim", {"identifiers": {"x": "@a_b"}, "channel": "x"},
                    {"X-OneKnock-Operator": "alice", "Content-Type": "application/json"})[0] == 503
        assert reg.stats()["people"] == 0
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_open_mode_refuses_anything_that_came_through_a_proxy(served):
    base, reg = served
    h = {"X-OneKnock-Operator": "alice", "Content-Type": "application/json"}
    for fwd in ({"X-Forwarded-For": "203.0.113.9"}, {"Forwarded": "for=203.0.113.9"}, {"Via": "1.1 proxy"}):
        code, data, _ = _raw(base, "POST", "/api/claim", {"identifiers": {"x": "@a_b"}, "channel": "x"}, {**h, **fwd})
        assert code == 403 and "proxy" in json.loads(data)["error"]
    assert reg.stats()["people"] == 0


def _rpc(base, method, params=None, token=None, id_=1):
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}, **({"id": id_} if id_ else {})}
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
         **({"Authorization": "Bearer " + token} if token else {})}
    code, data, _ = _raw(base, "POST", "/mcp", msg, h)
    return code, json.loads(data) if data else None


def test_agents_can_use_the_server_directly_over_http_mcp(token_server):
    """No local install: a URL and a token. The token decides the operator, as everywhere else."""
    base, tokens = token_server
    assert _rpc(base, "initialize", {"protocolVersion": "2025-06-18"})[0] == 401
    assert _rpc(base, "tools/list", token="ok_guess")[0] == 401
    code, init = _rpc(base, "initialize", {"protocolVersion": "2025-06-18"}, tokens["alice"])
    assert code == 200 and init["result"]["serverInfo"]["name"] == "oneknock"
    assert _rpc(base, "notifications/initialized", token=tokens["alice"], id_=None) == (202, None)
    assert len(_rpc(base, "tools/list", token=tokens["alice"])[1]["result"]["tools"]) == 7

    def call(who, tool, **args):
        return _rpc(base, "tools/call", {"name": tool, "arguments": args}, tokens[who])[1]["result"]
    who = {"linkedin": "in/asha-rao-example", "email": "asha.rao@example.org"}
    got = call("alice", "oneknock_claim", channel="email", label="Asha Rao", **who)
    pid = got["structuredContent"]["person"]["person_id"]
    assert got["structuredContent"]["outcome"] == "granted"
    assert call("bob", "oneknock_check", linkedin="in/asha-rao-example")["structuredContent"]["verdict"] == "taken"
    assert call("bob", "oneknock_claim", channel="x", **who)["structuredContent"]["outcome"] == "taken"
    assert call("bob", "oneknock_release", person_id=pid)["structuredContent"]["outcome"] == "not_yours"
    assert call("alice", "oneknock_sent", person_id=pid, note="b1")["structuredContent"]["outcome"] == "recorded"
    mine = call("alice", "oneknock_list", mine=True)["structuredContent"]["people"]
    assert [p["person_id"] for p in mine] == [pid]
    assert call("bob", "oneknock_list", mine=True)["structuredContent"]["people"] == []
    assert call("bob", "oneknock_stop", person_id=pid)["structuredContent"]["outcome"] == "suppressed"


def test_http_mcp_reports_bad_calls_and_offers_no_stream(token_server):
    base, tokens = token_server
    for args in ({"channel": "email"}, {"channel": "pigeon", "x": "@asha"}, {"channel": "x", "x": "@asha", "same_as": [1]}):
        code, r = _rpc(base, "tools/call", {"name": "oneknock_claim", "arguments": args}, tokens["alice"])
        assert code == 200 and r["result"]["isError"] is True
    code, r = _rpc(base, "tools/call", {"name": "oneknock_claim", "arguments": "x"}, tokens["alice"])
    assert code == 200 and r["error"]["code"] == -32602
    assert _raw(base, "GET", "/mcp", headers={"Authorization": "Bearer " + tokens["alice"]})[0] == 405


# ---- a CSV picked in the dashboard: read on the server, by the code the command line uses

def _csv(base, text, who="alice", encoding="utf-8", **body):
    import base64
    h = {"Content-Type": "application/json", "X-OneKnock-Operator": who}
    code, data, _ = _raw(base, "POST", "/api/import/csv",
                         {"file": base64.b64encode(text.encode(encoding)).decode(), "channel": "email", **body}, h)
    return code, json.loads(data)


def test_the_dashboard_imports_a_file_the_way_the_command_line_does(served):
    base, reg = served
    bob = Client(base, operator="bob")
    bob.claim({"email": "ben.okoro@example.org"}, "linkedin")
    bob.sent(identifiers={"email": "ben.okoro@example.org"})
    text = ("E-mail;Full Name;Company;Status;Date\r\n"
            "zoe.mueller@example.org;Zoë Müller;Beispiel GmbH;sent;21/12/2026\r\n"
            "ben.okoro@example.org;Ben Okoro;Sample Clinic;emailed;03/04/2026\r\n"
            "chen.wei@example.org;Chen Wei;Demo Labs;queued;\r\n"
            "not-an-address;;;sent;\r\n"
            "jo.lee@example.org,;Jo Lee;Demo Labs;sent;2999-12-05\r\n")
    code, out = _csv(base, text, encoding="cp1252")
    assert code == 200 and out["applied"] is False and reg.stats()["states"]["sent"] == 1       # bob's, nothing new
    assert out["summary"] == {"imported": 2, "conflict": 1, "invalid": 1}
    assert [(r["line"], r["outcome"]) for r in out["rows"]] == [(2, "imported"), (3, "conflict"), (5, "invalid"),
                                                                 (6, "imported")]
    assert "bob already contacted" in out["rows"][1]["reason"] and "future" in out["rows"][3]["notes"][0]
    assert "email address" in out["rows"][2]["reason"]
    assert [s["line"] for s in out["skipped"]] == [4]
    code, done = _csv(base, text, encoding="cp1252", apply=True)
    assert code == 200 and done["applied"] is True and done["summary"] == out["summary"]
    zoe = reg.check({"email": "ZOE.MUELLER@example.org"}, viewer="bob")["matches"][0]
    assert zoe["owner"] == "alice" and zoe["sent_at"].startswith("2026-12-21")
    assert _csv(base, text, encoding="cp1252", apply=True)[1]["summary"] == {"unchanged": 2, "conflict": 1, "invalid": 1}
    assert zoe["label"] is None                    # names stay out of the list unless the person importing asks
    more = "email,name,company,label\nhana.ito@example.org,Hana Ito,Sample Clinic,\nivan.p@example.org,Ivan Petrov,,VIP\n"
    assert _csv(base, more, apply=True, labels=True)[1]["summary"] == {"imported": 2}
    assert {p["label"] for p in reg.people() if p["label"]} == {"Hana Ito, Sample Clinic", "VIP"}


def test_a_file_the_dashboard_cannot_use_gets_a_plain_answer_not_an_error_page(served):
    base, reg = served
    h = {"Content-Type": "application/json", "X-OneKnock-Operator": "alice"}
    for text, words in (("", "empty"), ("notes,when\nhello,2026-12-01\n", "no column"),
                        ("email\n" + "p@example.org\n" * 5001, "5000 at a time")):
        code, out = _csv(base, text)
        assert code == 400 and words in out["error"], (code, out)
    for file in ("not base64 !!", None, 7, ["x"]):
        code, data, _ = _raw(base, "POST", "/api/import/csv", {"file": file}, h)
        assert code == 400, (file, code, data)
    code, out = _csv(base, "email\na@example.org\n", channel="pigeon")
    assert code == 400 and "channel" in out["error"]
    assert _csv(base, "email\na@example.org\n", channel=["email"])[0] == 200         # no usable default: rows say so
    assert reg.stats()["people"] == 0


def test_a_registry_file_removed_under_a_running_server_is_not_replaced_by_an_empty_one(served):
    import os
    base, reg = served
    alice = Client(base, operator="alice")
    assert alice.claim({"email": "asha.rao@example.org"}, "email")["outcome"] == "granted"
    for end in ("", "-wal", "-shm"):
        if os.path.exists(reg.path + end):
            os.remove(reg.path + end)
    code, data, _ = _raw(base, "POST", "/api/check", {"identifiers": {"email": "asha.rao@example.org"}},
                         {"Content-Type": "application/json", "X-OneKnock-Operator": "bob"})
    assert code == 503 and "missing" in json.loads(data)["error"]          # not 200 "free"
    with pytest.raises(ClientError, match="missing"):
        Client(base, operator="bob").claim({"email": "asha.rao@example.org"}, "email")
    assert not os.path.exists(reg.path)


# ---- a value of the wrong kind is refused with a reason, never acted on as something else

def _post(base, path, body, who="alice"):
    code, data, _ = _raw(base, "POST", path, body, {"Content-Type": "application/json", "X-OneKnock-Operator": who})
    return code, json.loads(data or b"{}")


def test_a_value_of_the_wrong_kind_is_never_acted_on_as_something_else(served):
    """The text "false" was read as true, `true` as record 1 and 2.9 as record 2: a claim was granted past a
    look-alike, and somebody else's record was marked do not contact."""
    base, reg = served
    name = {"name": "Asha Rao", "org": "Example Health"}
    one = _post(base, "/api/claim", {"identifiers": {"email": "asha.rao@example.org", **name}, "channel": "email"})
    assert one[0] == 200 and one[1]["person"]["person_id"] == 1
    look = {"identifiers": {"email": "a.rao@example.org", **name}, "channel": "email"}
    assert _post(base, "/api/claim", look, "bob")[1]["outcome"] == "possible_match"
    for wrong in ("false", "true", 1, 0, "no", []):
        code, out = _post(base, "/api/claim", {**look, "override_weak": wrong}, "bob")
        assert code == 400 and "true or false" in out["error"], wrong
    for path in ("/api/suppress", "/api/sent", "/api/release"):
        for wrong in (True, 1.0, 2.9, "1", "abc", [1], -1, 0, 10 ** 30, {"id": 1}):
            code, out = _post(base, path, {"person_id": wrong}, "bob")
            assert code == 400 and "record number" in out["error"], (path, wrong)
    for wrong in (True, "1", 1.5):
        assert _post(base, "/api/claim", {**look, "same_as": wrong}, "bob")[0] == 400
    assert reg.people()[0]["state"] == "claimed" and reg.stats()["people"] == 1
    # an identifier under a name the registry doesn't know was dropped, and the claim made without it
    code, out = _post(base, "/api/claim", {"identifiers": {"linkedin": "in/gita-menon", "Email": "gita.menon@example.org",
                                                           "twitter": "@gita"}, "channel": "linkedin"})
    assert code == 400 and "'Email'" in out["error"] and "'twitter'" in out["error"] and reg.stats()["people"] == 1
    for body, word in (({"ttl_hours": 0}, "ttl_hours"), ({"ttl_hours": "abc"}, "ttl_hours"), ({"ttl_hours": -5}, "ttl_hours"),
                       ({"ttl_hours": True}, "ttl_hours"), ({"label": 7}, "label"), ({"channel": ["email"]}, "channel"),
                       ({"channel": None}, "channel")):
        code, out = _post(base, "/api/claim", {"identifiers": {"email": "new@example.org"}, "channel": "email", **body})
        assert code == 400 and word in out["error"], body
    assert _post(base, "/api/sent", {"person_id": 1, "note": 7})[0] == 400
    for bad in ('{"a":' * 10000, "[" * 60000):
        code, _, _ = _raw_bytes(base, "POST", "/api/check", bad.encode(), {"Content-Type": "application/json",
                                                                          "X-OneKnock-Operator": "alice"})
        assert code == 400
    assert _post(base, "/api/claim", {"identifiers": {"email": "ok@example.org"}, "channel": "email",
                                      "label": "broken \ud83d half"})[1]["person"]["label"] == "broken half"
    h = {"X-OneKnock-Operator": "alice"}
    for query, word in (("limit=abc", "limit"), ("limit=-1", "limit"), ("state=contacted", "state"), ("q=" + "x" * 60000, "shorter")):
        code, data, _ = _raw(base, "GET", "/api/people?" + query, headers=h)
        assert code == 400 and word in json.loads(data)["error"], query[:20]
    assert _raw(base, "GET", "/api/events?limit=abc", headers=h)[0] == 400
    for kind in ("text/plain;json", "text/json-ish", ""):
        assert _raw(base, "POST", "/api/check", {"identifiers": {"x": "@a_b"}}, {**h, "Content-Type": kind})[0] == 415
    code, data, _ = _raw(base, "POST", "/api/check", {"identifiers": {"x": "@a_b"}},
                         {**h, "Content-Type": "application/json", "Origin": "http://["})
    assert code == 403


def _raw_bytes(base, method, path, body, headers):
    u = urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data, _headers(r)


# ---- connections that go quiet, too many at once, and refusals that must be heard

def test_a_request_that_goes_quiet_is_dropped_and_a_refusal_reaches_whoever_is_still_sending(served, monkeypatch):
    import socket
    import oneknock.server as srv
    base, reg = served
    monkeypatch.setattr(srv, "READ_SECONDS", 0.4)
    u = urlparse(base)
    for start in (b"POST /api/claim HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-OneKnock-Operator: alice\r\n"
                  b"Content-Type: application/json\r\nContent-Length: 500\r\n\r\n{",                 # a body that never ends
                  b"GET /api/health HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-Slow: "):      # headers that never end
        with socket.create_connection((u.hostname, u.port), timeout=5) as s:
            s.sendall(start)
            got = b""
            while chunk := s.recv(65536):                # returns b"" when the server lets go
                got += chunk
        assert b" 200 " not in got
    # refused, and told so, though a megabyte was still on its way
    big = {"identifiers": {"email": "a@example.org"}, "channel": "email", "label": "x" * 1_000_000}
    h = {"Content-Type": "application/json"}
    code, data, _ = _raw(base, "POST", "/api/claim", big, {**h, "X-OneKnock-Operator": "alice"})
    assert code == 413 and json.loads(data)["error"] == "too large"
    code, data, _ = _raw(base, "POST", "/api/claim", big, h)
    assert code == 401 and "say who you are" in json.loads(data)["error"]
    assert reg.stats()["people"] == 0
    assert _raw(base, "GET", "/api/health")[0] == 200


def test_past_its_ceiling_the_server_says_busy_instead_of_queueing(tmp_path):
    import socket
    import threading as th
    reg = Registry(tmp_path / "busy.db")
    httpd = make_server(reg, "127.0.0.1", 0)
    httpd.slots = th.BoundedSemaphore(3)
    th.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        idle = [socket.create_connection(("127.0.0.1", httpd.server_address[1]), timeout=5) for _ in range(3)]
        for s in idle:
            s.sendall(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")       # served, then kept open
            assert b" 200 " in s.recv(65536)
        code, data, headers = _raw(base, "GET", "/api/health")
        assert code == 503 and json.loads(data)["error"].startswith("the server is busy") and headers["Retry-After"] == "5"
        for s in idle:
            s.close()
        for _ in range(50):
            if _raw(base, "GET", "/api/health")[0] == 200:
                break
        assert _raw(base, "GET", "/api/health")[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def _server_of(reg):
    for obj in __import__("gc").get_objects():          # the fixture's server
        if type(obj).__name__ == "Server" and getattr(obj, "registry", None) is reg:
            return obj


def test_an_import_that_arrives_slowly_or_is_never_read_keeps_nobody_else_from_importing(served):
    """An import held its place while its body arrived and until its answer was read. Two requests that dripped in,
    from anybody with a token, stopped imports and exports for every project."""
    import socket
    import threading as th
    import time
    base, reg = served
    httpd = _server_of(reg)
    u = urlparse(base)
    row = {"identifiers": {"x": "@example_gita"}, "channel": "x"}
    body = json.dumps({"rows": [dict(row, owner="alice")]}).encode()

    def hold(who):          # a request whose body has not come yet
        s = socket.create_connection((u.hostname, u.port), timeout=10)
        s.sendall(b"POST /api/import HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-OneKnock-Operator: " + who.encode()
                  + b"\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body))
        return s
    slow = [hold("alice"), hold("bob")]
    time.sleep(0.3)
    # the two that are still arriving hold no place among the two that may be worked on: carol's goes straight through
    code, out = _post(base, "/api/import", {"rows": [dict(row, owner="carol")], "apply": True}, "carol")
    assert code == 200 and out["summary"] == {"imported": 1}
    code, _, headers = _raw(base, "GET", "/api/export", headers={"X-OneKnock-Operator": "carol"})
    assert code == 200
    # one at a time for each caller: alice's second is refused while her first is still coming
    code, out = _post(base, "/api/import", {"rows": []}, "alice")
    assert code == 429 and "already have an import running" in out["error"]
    for s in slow:
        s.sendall(body)
        assert b" 200 " in s.recv(65536)
        s.close()
    assert _post(base, "/api/import", {"rows": []}, "alice")[0] == 200
    # only so many bodies are held at once, whoever they are from
    httpd.uploads = th.BoundedSemaphore(1)
    held = hold("dave")
    time.sleep(0.3)
    code, out = _post(base, "/api/import", {"rows": []}, "erin")
    assert code == 429 and "busy with other imports" in out["error"]
    held.sendall(body)
    assert b" 200 " in held.recv(65536)
    held.close()
    assert _post(base, "/api/import", {"rows": []}, "erin")[0] == 200
    assert httpd._importing == set() and httpd._crowd == {}


def test_a_request_with_far_too_many_headers_and_one_visitor_with_too_many_requests(tmp_path, monkeypatch):
    import socket
    import threading as th
    import oneknock.server as srv
    reg = Registry(tmp_path / "t.db")
    token = reg.add_operator("alice")
    httpd = make_server(reg, "127.0.0.1", 0, shared=True)
    th.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    auth = {"Authorization": "Bearer " + token}
    try:
        # headers: a megabyte of them used to be read and kept, per connection
        code, _, _ = _raw(base, "GET", "/api/health", headers={"X-Pad": "a" * 40000})
        assert code == 431
        code, _, _ = _raw(base, "GET", "/api/health", headers={f"X-Pad-{i}": "a" * 900 for i in range(40)})
        assert code == 431
        assert _raw(base, "GET", "/api/health", headers={"X-Pad": "a" * 20000})[0] == 200
        # one visitor's requests in flight: past the limit they are refused, and other visitors are not
        monkeypatch.setattr(srv, "MAX_PER_VISITOR", 2)
        u = urlparse(base)
        held = []
        for _ in range(2):
            s = socket.create_connection((u.hostname, u.port), timeout=10)
            s.sendall(b"POST /api/claim HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + token.encode()
                      + b"\r\nX-Forwarded-For: 203.0.113.7\r\nContent-Type: application/json\r\nContent-Length: 50\r\n\r\n")
            held.append(s)
        __import__("time").sleep(0.3)
        code, data, _ = _raw(base, "GET", "/api/me", headers={**auth, "X-Forwarded-For": "203.0.113.7"})
        assert code == 429 and b"too many requests at once" in data
        assert _raw(base, "GET", "/api/me", headers={**auth, "X-Forwarded-For": "203.0.113.8"})[0] == 200
        for s in held:
            s.close()
        for _ in range(50):
            if _raw(base, "GET", "/api/me", headers={**auth, "X-Forwarded-For": "203.0.113.7"})[0] == 200:
                break
            __import__("time").sleep(0.05)
        assert _raw(base, "GET", "/api/me", headers={**auth, "X-Forwarded-For": "203.0.113.7"})[0] == 200
        assert httpd._crowd == {}
        # a header line Python can't read ends the header block for it, Content-Length and all
        with socket.create_connection((u.hostname, u.port), timeout=5) as s:
            s.sendall(b"POST /api/check HTTP/1.1\r\nHost: x\r\nX-Odd : 1\r\nAuthorization: Bearer " + token.encode()
                      + b"\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}")
            got = b""
            while chunk := s.recv(65536):
                got += chunk
        assert got.count(b"HTTP/1.1 ") == 1 and got.startswith(b"HTTP/1.1 400") and b"Connection: close" in got
        # an address that can't be taken apart is the sender's mistake
        with socket.create_connection((u.hostname, u.port), timeout=5) as s:
            s.sendall(b"GET http://[::1/x HTTP/1.1\r\nHost: x\r\n\r\n")
            assert s.recv(65536).startswith(b"HTTP/1.1 400")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_batch_of_tool_calls_cannot_ask_for_megabytes(served, monkeypatch):
    import oneknock.server as srv
    base, reg = served
    for i in range(30):
        reg.claim("alice", {"email": f"p{i}@example.org"}, "email", label="x" * 100)
    monkeypatch.setattr(srv, "MCP_ANSWER", 20000)
    calls = [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "oneknock_list", "arguments": {}}}
             for i in range(10)]
    code, data, _ = _raw(base, "POST", "/mcp", calls, {"Content-Type": "application/json", "X-OneKnock-Operator": "alice"})
    answers = json.loads(data)
    done = [a for a in answers if "result" in a]
    assert code == 200 and len(answers) == 10 and 1 <= len(done) < 10
    assert all("send the rest separately" in a["error"]["message"] for a in answers if "error" in a)
    assert [a["id"] for a in answers] == list(range(10))


def test_small_things_about_addresses_and_methods(served):
    base, _ = served
    port = urlparse(base).port
    h = {"X-OneKnock-Operator": "alice"}
    for host in (f"LOCALHOST:{port}", f"localhost.:{port}", "localhost", "[::1]", f"[::1]:{port}", f"127.0.0.1:{port}"):
        assert _raw(base, "GET", "/api/me", headers={**h, "Host": host})[0] == 200, host
    for host in ("evil.example.org", f"evil.example.org:{port}", "localhost.evil.example.org", ""):
        assert _raw(base, "GET", "/api/me", headers={**h, "Host": host})[0] == 403, host
    for method, path, allow in (("DELETE", "/mcp", "POST"), ("PUT", "/api/claim", "POST"), ("GET", "/api/claim", "POST"),
                                ("PATCH", "/api/people", "GET, HEAD, POST"), ("OPTIONS", "/", "GET, HEAD, POST")):
        code, data, headers = _raw(base, method, path, headers=h)
        assert code == 405 and headers["Allow"] == allow and "error" in json.loads(data), (method, path)
    code, data, headers = _raw(base, "GET", "/nothing-here", headers={"Accept": "text/html,*/*"})
    assert code == 404 and headers["Content-Type"].startswith("text/html") and b"Go to OneKnock" in data
    assert b'href="/base.css"' in data and b'href="/app"' in data and "style-src 'self'" in headers["Content-Security-Policy"]
    assert _raw(base, "GET", "/nothing-here")[0] == 404 and _raw(base, "GET", "/app/")[2]["Location"] == "/app"
    assert _raw(base, "GET", "/api/health")[2]["Server"] == "OneKnock/0.1.0"          # not which Python runs it
    # several MCP messages in one request, as the 2025-03-26 protocol allows
    code, data, _ = _raw(base, "POST", "/mcp", [{"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, 7],
                         {**h, "Content-Type": "application/json"})
    answers = json.loads(data)
    assert code == 200 and [a.get("id") for a in answers] == [1, 2, None] and answers[2]["error"]["code"] == -32600


def test_the_dashboard_import_says_how_each_status_was_read_and_takes_the_files_own_word_for_sent(served):
    base, reg = served
    text = ("Email,Stage\na@example.org,Replied\nb@example.org,Nurture\nc@example.org,nurture\nd@example.org,Queued\n"
            "e@example.org,Unsubscribed\n")
    code, out = _csv(base, text)
    assert code == 200 and out["summary"] == {"imported": 1, "do_not_contact": 1}
    assert out["statuses"] == [{"status": "Replied", "read": "sent", "rows": 1},
                               {"status": "Nurture", "read": "left out", "rows": 2},
                               {"status": "Queued", "read": "left out", "rows": 1},
                               {"status": "Unsubscribed", "read": "do not contact", "rows": 1}]
    assert out["columns"] == [{"name": "Email", "read": "an email address"}, {"name": "Stage", "read": "a status"}]
    assert out["name_only"] == 0
    seen = _csv(base, "Name,Company,Phone\nAsha Rao,Example,555\n")[1]
    assert seen["name_only"] == 1 and {"name": "Phone", "read": None} in seen["columns"]
    code, out = _csv(base, text, sent=["Nurture", 7, None], apply=True)
    assert code == 200 and out["summary"] == {"imported": 3, "do_not_contact": 1}
    assert reg.stats()["states"] == {"claimed": 0, "sent": 3, "do_not_contact": 1, "free": 0, "expired": 0}
    assert _csv(base, text, sent="Nurture")[1]["summary"] == {"unchanged": 1, "do_not_contact": 1}      # not a list: ignored


# ---- corrections from the list: undo a "sent", take up a claim that ran out, download the list

def test_undo_renew_and_export_over_http(served):
    import csv as csvlib
    import io
    base, reg = served
    h = {"X-OneKnock-Operator": "alice"}
    pid = _post(base, "/api/claim", {"identifiers": {"email": "asha.rao@example.org"}, "channel": "email",
                                     "label": "=HYPERLINK(\"http://evil.example.org\")"})[1]["person"]["person_id"]
    assert _post(base, "/api/sent", {"person_id": pid})[0] == 200
    code, out = _post(base, "/api/unsend", {"person_id": pid}, "bob")
    assert code == 409 and out["outcome"] == "not_yours"
    code, out = _post(base, "/api/unsend", {"person_id": pid})
    assert code == 200 and out["outcome"] == "undone" and out["person"]["state"] == "claimed"
    assert _post(base, "/api/unsend", {"person_id": 999})[0] == 404
    assert _post(base, "/api/unsend", {"person_id": "1"})[0] == 400
    code, out = _post(base, "/api/renew", {"person_id": pid, "ttl_hours": 100})
    assert code == 200 and out["outcome"] == "granted"
    assert _post(base, "/api/renew", {"person_id": pid}, "bob")[1]["outcome"] == "not_yours"
    assert _post(base, "/api/renew", {"person_id": pid, "ttl_hours": "soon"})[0] == 400
    for path in ("/api/unsend", "/api/renew"):
        assert _raw(base, "GET", path, headers=h)[0] == 405
    code, data, headers = _raw(base, "GET", "/api/export", headers=h)
    assert code == 200 and headers["Content-Type"] == "text/csv; charset=utf-8" and data.startswith(b"\xef\xbb\xbf")
    assert re.fullmatch(r'attachment; filename="oneknock-list-\d{4}-\d\d-\d\d\.csv"', headers["Content-Disposition"])
    rows = list(csvlib.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert rows[0][:4] == ["record", "label", "known by", "state"] and len(rows) == 2
    assert rows[1][1].startswith("'=HYPERLINK") and rows[1][3] == "claimed" and rows[1][4] == "alice"
    assert _raw(base, "GET", "/api/export")[0] == 401
    assert Client(base, operator="alice").export().splitlines()[0].startswith("record,label,")


def test_a_request_with_two_lengths_is_refused_and_nothing_after_it_is_read(served):
    """A bare carriage return inside a header value is a line break to Python's header parser, so a client could
    smuggle a second Content-Length in. Believing the first, the server left the body on the connection, and a
    proxy that reuses connections would have had it answered as the next person's request."""
    import socket
    base, reg = served
    u = urlparse(base)
    inner = b"POST /api/suppress HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-OneKnock-Operator: mallory\r\n" \
            b"Content-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"
    head = b"POST /api/check HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-OneKnock-Operator: alice\r\n" \
           b"Content-Type: application/json\r\n"
    for lengths in (b"User-Agent: a\rContent-Length: 0\r\nContent-Length: %d\r\n" % len(inner),
                    b"Content-Length: 0\r\nContent-Length: %d\r\n" % len(inner),
                    b"Content-Length: %d\r\nContent-Length: %d\r\n" % (len(inner), len(inner))):
        with socket.create_connection((u.hostname, u.port), timeout=5) as s:
            s.sendall(head + lengths + b"\r\n" + inner)
            got = b""
            while chunk := s.recv(65536):               # ends because the server closes the connection
                got += chunk
        assert got.count(b"HTTP/1.1 ") == 1 and got.startswith(b"HTTP/1.1 400") and b"Connection: close" in got, lengths
        assert b"more than one Content-Length" in got
    assert reg.stats()["people"] == 0 and _raw(base, "GET", "/api/health")[0] == 200


def test_a_client_that_hangs_up_leaves_no_traceback_in_the_log(served, capsys):
    import socket
    import struct
    import time
    base, _ = served
    u = urlparse(base)
    for _ in range(5):
        s = socket.create_connection((u.hostname, u.port), timeout=5)
        s.sendall(b"GET /api/health HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\n\r\n")
        assert b" 200 " in s.recv(65536)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))     # close with a reset
        s.close()
    time.sleep(0.5)
    assert _raw(base, "GET", "/api/health")[0] == 200
    assert "Traceback" not in capsys.readouterr().err


def test_a_request_that_drips_in_is_cut_off_however_steadily_it_drips(served, monkeypatch):
    """A socket timeout measures silence. One byte every fraction of a second is never silent, so a request could be
    kept arriving for as long as its sender liked, and a few hundred such senders were every connection there is."""
    import socket
    import time
    import oneknock.server as srv
    base, reg = served
    monkeypatch.setattr(srv, "READ_SECONDS", 0.6)
    u = urlparse(base)
    head = (b"POST /api/claim HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\nX-OneKnock-Operator: alice\r\n"
            b"Content-Type: application/json\r\n")
    body = json.dumps({"identifiers": {"email": "slow@example.org"}, "channel": "email", "label": "x" * 200}).encode()
    for start, rest in ((head + b"Content-Length: %d\r\n\r\n" % len(body), body),          # the body, a byte at a time
                        (b"GET /api/health HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\n", b"X-Pad: " + b"a" * 200)):
        began, cut = time.monotonic(), None
        with socket.create_connection((u.hostname, u.port), timeout=5) as s:
            s.sendall(start)
            try:
                for i in range(len(rest)):
                    s.sendall(rest[i:i + 1])
                    time.sleep(0.1)                      # never quiet for as long as the timeout
                    if time.monotonic() - began > 6:
                        break
            except OSError:
                cut = time.monotonic() - began
            if cut is None:                             # some systems let the writes through and only show it on a read
                s.settimeout(1)
                try:
                    cut = time.monotonic() - began if s.recv(65536) == b"" or True else None
                except OSError:
                    cut = time.monotonic() - began
        assert cut is not None and cut < 5, cut         # not the twenty seconds the whole drip would have taken
    assert reg.stats()["people"] == 0 and _raw(base, "GET", "/api/health")[0] == 200


def test_a_place_is_given_back_when_no_thread_can_be_started_and_ipv6_loopback_can_be_listened_on(tmp_path, monkeypatch):
    import socketserver
    import threading as th
    reg = Registry(tmp_path / "t.db")
    httpd = make_server(reg, "127.0.0.1", 0)
    httpd.slots = th.BoundedSemaphore(2)

    def no_thread(self, request, client_address):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(socketserver.ThreadingMixIn, "process_request", no_thread)
    for _ in range(5):
        with pytest.raises(RuntimeError):
            httpd.process_request(None, ("127.0.0.1", 1))
    assert httpd.slots._value == 2                      # each failure used to cost a place for good
    httpd.server_close()
    monkeypatch.undo()
    try:
        six = make_server(reg, "::1", 0)
    except OSError:
        pytest.skip("no IPv6 loopback on this machine")
    th.Thread(target=six.serve_forever, daemon=True).start()
    try:
        assert _raw(f"http://[::1]:{six.server_address[1]}", "GET", "/api/health")[0] == 200
    finally:
        six.shutdown()
        six.server_close()


def test_an_import_can_be_taken_back_over_http_by_whoever_made_it(served):
    base, reg = served
    h = lambda who: {"Content-Type": "application/json", "X-OneKnock-Operator": who}       # noqa: E731
    code, out = _csv(base, "Email,Status\nasha.rao@example.org,sent\nben.okoro@example.org,sent\n", apply=True)
    assert code == 200 and out["summary"] == {"imported": 2} and out["import_id"] == 1
    assert "import_id" not in _csv(base, "Email,Status\ncara@example.org,sent\n")[1]             # a preview has none
    code, data, _ = _raw(base, "GET", "/api/imports", headers=h("alice"))
    mine = json.loads(data)["imports"]
    assert code == 200 and [(i["import_id"], i["rows"]) for i in mine] == [(1, 2)] and mine[0]["until"] > mine[0]["at"]
    assert json.loads(_raw(base, "GET", "/api/imports", headers=h("bob"))[1]) == {"imports": []}
    undo = lambda who, n: _raw(base, "POST", "/api/import/undo", {"import_id": n}, h(who))    # noqa: E731
    code, data, _ = undo("bob", 1)
    assert code == 409 and json.loads(data) == {"outcome": "not_yours"}
    assert undo("alice", 7)[0] == 404 and undo("alice", "1")[0] == 400 and undo("alice", None)[0] == 400
    assert _raw(base, "GET", "/api/import/undo", headers=h("alice"))[0] == 405
    code, data, _ = undo("alice", 1)
    assert code == 200 and json.loads(data) == {"outcome": "undone", "undone": 2, "left": 0}
    assert reg.stats()["people"] == 0 and Client(base, operator="bob").claim(
        {"email": "asha.rao@example.org"}, "email")["outcome"] == "granted"
    code, data, _ = undo("alice", 1)
    assert code == 409 and json.loads(data) == {"outcome": "too_late"}
    assert json.loads(_raw(base, "GET", "/api/imports", headers=h("alice"))[1]) == {"imports": []}
    assert Client(base, operator="alice").imports() == []


def test_a_connection_that_never_says_anything_is_let_go_sooner_than_one_in_use(served, monkeypatch):
    """A few hundred connections that were opened and left silent held every place there is for two and a half
    minutes, and could then be opened again."""
    import socket
    import time
    import oneknock.server as srv
    base, _ = served
    monkeypatch.setattr(srv, "READ_SECONDS", 0.5)
    u = urlparse(base)
    with socket.create_connection((u.hostname, u.port), timeout=5) as silent, \
            socket.create_connection((u.hostname, u.port), timeout=5) as used:
        def ask():
            used.sendall(b"GET /api/health HTTP/1.1\r\nHost: " + u.netloc.encode() + b"\r\n\r\n")
            got = b""
            while not got.endswith(b"}"):
                more = used.recv(65536)
                assert more, "the connection in use was closed"
                got += more
            return got
        assert b" 200 " in ask()
        began = time.monotonic()
        assert silent.recv(100) == b"" and time.monotonic() - began < 3          # let go
        time.sleep(0.8)                                     # quiet for longer than that, after a request: still there
        assert b" 200 " in ask()
