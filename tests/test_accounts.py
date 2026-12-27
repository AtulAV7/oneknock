"""Email sign-in, projects and agent tokens, over real HTTP. Nothing is sent: the mailer is a list."""
import json
import re
import socket
import subprocess
import sys
import threading
from urllib.parse import urlparse

import pytest

from oneknock.accounts import Accounts, Refused
from oneknock.client import Client, ClientError
from oneknock.registry import Invalid
from oneknock.server import make_server
from test_mcp_and_cli import SRC
from test_server import _raw, loaded_by

ALICE, BOB, EVE = "alice@example.org", "bob@example.org", "eve@example.org"
WHO = {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example"}


class Site:
    def __init__(self, tmp_path, clock, hosted=False, **kw):
        self.acc = Accounts(tmp_path / "data", clock=clock, **kw)
        self.acc.add_user(ALICE)
        self.mail = []
        self.httpd = make_server(None, "127.0.0.1", 0, shared=True, accounts=self.acc,
                                 mailer=lambda *m: self.mail.append(m), public_url="https://knock.example", hosted=hosted)
        self.httpd.mail_in_background = False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.asked = None           # the cookie that marks this "browser" while it signs in

    def post(self, path, body=None, cookie=None, project=None, **headers):
        if path == "/auth/login" and cookie is None:
            cookie = self.asked     # as a browser would: the code is typed where it was asked for
        h = {"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {}),
             **({"X-OneKnock-Project": project} if project else {}), **headers}
        code, data, got = _raw(self.base, "POST", path, body or {}, h)
        return code, json.loads(data or b"null"), got

    def get(self, path, cookie=None, project=None):
        h = {**({"Cookie": cookie} if cookie else {}), **({"X-OneKnock-Project": project} if project else {})}
        code, data, _ = _raw(self.base, "GET", path, headers=h)
        return code, json.loads(data or b"null")

    def code_for(self, email):
        code, _, h = self.post("/auth/code", {"email": email}, cookie=self.asked)
        assert code == 200
        self.asked = h["Set-Cookie"].split(";")[0]
        to, _, text = self.mail[-1]
        assert to == email
        return re.search(r"\b(\d{4} \d{4})\b", text).group(1)

    def sign_in(self, email):
        code, _, h = self.post("/auth/login", {"email": email, "code": self.code_for(email)})
        assert code == 200
        self.last = h                           # the answer's headers, for a test that looks at the cookies
        return h["Set-Cookie"].split(";")[0]

    def project(self, cookie, name="Outreach"):
        return self.post("/api/projects", {"name": name}, cookie)[1]["project"]["id"]


@pytest.fixture
def site(tmp_path, clock):
    s = Site(tmp_path, clock)
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


# ---- signing in

def test_sign_in_with_an_emailed_code(site):
    assert _raw(site.base, "GET", "/api/health")[1].find(b'"auth": "email"') > 0
    assert site.get("/api/me")[0] == 401
    code = site.code_for(ALICE)
    status, _, h = site.post("/auth/login", {"email": " Alice@Example.org ", "code": code.replace(" ", "")})
    assert status == 200
    for part in ("__Host-oneknock=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
        assert part in h["Set-Cookie"]
    cookie = h["Set-Cookie"].split(";")[0]
    assert site.get("/api/me", cookie)[1] == {"operator": ALICE, "projects": [], "project": None}
    assert site.post("/auth/login", {"email": ALICE, "code": code})[0] == 401          # a code works once
    assert site.post("/auth/logout", cookie=cookie)[0] == 200
    assert site.get("/api/me", cookie)[0] == 401


def test_a_stranger_gets_the_same_answer_but_no_email(site):
    known, unknown = site.post("/auth/code", {"email": ALICE}), site.post("/auth/code", {"email": EVE})
    assert known[:2] == unknown[:2] and [m[0] for m in site.mail] == [ALICE]
    assert site.post("/auth/code", {"email": "x@example.org\nBcc: all@example.org"})[0] == 400


def test_open_signup_lets_anyone_in(tmp_path, clock):
    s = Site(tmp_path, clock, signup="open")
    assert s.get("/api/me", s.sign_in(EVE))[0] == 200
    s.httpd.shutdown(), s.httpd.server_close()


def test_codes_expire_and_cannot_be_guessed(site, clock):
    good = site.code_for(ALICE)
    clock.forward(0.2)                                                        # 12 minutes
    assert site.post("/auth/login", {"email": ALICE, "code": good})[0] == 401
    good = site.code_for(ALICE)
    for _ in range(5):
        assert site.post("/auth/login", {"email": ALICE, "code": "0000 0000"})[0] == 401
    assert site.post("/auth/login", {"email": ALICE, "code": good})[0] == 401      # burnt after five wrong tries
    for _ in range(3):
        site.code_for(ALICE)
    assert site.post("/auth/code", {"email": ALICE})[0] == 429
    for i in range(5):                                                        # the limit doesn't reveal who is known
        assert site.post("/auth/code", {"email": EVE})[0] == 200
    assert site.post("/auth/code", {"email": EVE})[0] == 429


def test_sessions_end_and_other_sites_cannot_use_them(site, clock):
    cookie = site.sign_in(ALICE)
    assert site.post("/api/projects", {"name": "x"}, cookie, Origin="https://evil.example")[0] == 403
    clock.forward(24 * 31)
    assert site.get("/api/me", cookie)[0] == 401


# ---- projects

def test_people_added_to_a_project_share_one_registry(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice, "Launch")
    assert site.post("/api/members", {"email": BOB}, alice, p)[1]["added"] is True
    to, subject, text = site.mail[-1]
    assert to == BOB and ALICE in text and "Launch" not in subject + text and "https://knock.example" in text
    bob = site.sign_in(BOB)                                                   # being added is the invitation
    assert [(x["name"], x["role"]) for x in site.get("/api/me", bob)[1]["projects"]] == [("Launch", "member")]
    got = site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)
    assert got[0] == 200 and got[1]["person"]["owner"] == ALICE
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "x"}, bob, p)[1]["outcome"] == "taken"
    assert {m["email"]: m["role"] for m in site.get("/api/members", bob, p)[1]["members"]} == {
        ALICE: "owner", BOB: "member"}


def test_projects_are_closed_to_everyone_else(site):
    alice = site.sign_in(ALICE)
    p, q = site.project(alice), site.project(alice, "Other")
    site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)
    assert site.post("/api/check", {"identifiers": WHO}, alice, q)[1]["verdict"] == "free"     # separate lists
    site.acc.add_user(EVE)
    eve = site.sign_in(EVE)
    for path in ("/api/people", "/api/stats", "/api/events", "/api/members", "/api/tokens"):
        assert site.get(path, eve, p)[0] == 404 and site.get(path, None, p)[0] == 401
    for path, body in (("/api/claim", {"identifiers": WHO, "channel": "x"}), ("/api/members", {"email": EVE}),
                       ("/api/tokens", {"label": "x"}), ("/api/import", {"rows": []})):
        assert site.post(path, body, eve, p)[0] == 404
    assert site.get("/api/people", alice)[0] == 400                           # no project named
    assert site.get("/api/people", alice, "../accounts")[0] == 404


def test_only_the_owner_manages_people_and_removal_is_immediate(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    token = site.post("/api/tokens", {"label": "laptop"}, bob, p)[1]["token"]
    assert site.post("/api/members", {"email": EVE}, bob, p)[0] == 403
    assert site.post("/api/members/remove", {"email": ALICE}, bob, p)[0] == 403
    assert site.post("/api/members/remove", {"email": ALICE}, alice, p)[0] == 400       # never without an owner
    assert Client(site.base, token=token).me()["operator"] == BOB
    assert site.post("/api/members/remove", {"email": BOB}, alice, p)[0] == 200
    assert site.get("/api/people", bob, p)[0] == 404
    with pytest.raises(ClientError, match="token"):
        Client(site.base, token=token).stats()
    site.post("/api/members", {"email": BOB}, alice, p)                       # coming back doesn't revive old tokens
    with pytest.raises(ClientError, match="token"):
        Client(site.base, token=token).stats()
    assert site.post("/api/members/remove", {"email": BOB}, bob, p)[0] == 200      # anyone may leave


# ---- agents

def test_an_agent_token_is_one_person_in_one_project(site):
    alice = site.sign_in(ALICE)
    p, q = site.project(alice), site.project(alice, "Other")
    made = site.post("/api/tokens", {"label": "Claude on my laptop"}, alice, p)[1]
    agent = Client(site.base, token=made["token"])
    assert agent.claim(WHO, "email")["person"]["owner"] == ALICE
    assert site.get("/api/stats", alice, p)[1]["people"] == 1 and site.get("/api/stats", alice, q)[1]["people"] == 0
    h = {"Authorization": "Bearer " + made["token"]}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "oneknock_check", "arguments": {"email": WHO["email"]}}}
    assert site.post("/mcp", call, **h)[1]["result"]["structuredContent"]["verdict"] == "yours"
    assert site.post("/mcp", call, project=q, **h)[1]["result"]["structuredContent"]["verdict"] == "yours"
    # a token does outreach; it can't add people, open projects or make more tokens
    for path, body in (("/api/members", {"email": EVE}), ("/api/projects", {"name": "x"}), ("/api/tokens", {}),
                       ("/api/members/remove", {"email": ALICE})):
        assert site.post(path, body, project=p, **h)[0] == 403
    listed = site.get("/api/tokens", alice, p)[1]["tokens"]
    assert [t["label"] for t in listed] == ["Claude on my laptop"] and made["token"] not in json.dumps(listed)
    assert site.post("/api/tokens/revoke", {"id": listed[0]["id"]}, alice, p)[0] == 200
    with pytest.raises(ClientError, match="token"):
        agent.stats()


def test_you_can_only_see_and_revoke_your_own_tokens(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    token = site.post("/api/tokens", {}, alice, p)[1]
    assert site.get("/api/tokens", bob, p)[1]["tokens"] == []
    assert site.post("/api/tokens/revoke", {"id": token["id"]}, bob, p)[0] == 404
    assert Client(site.base, token=token["token"]).stats()["people"] == 0


def test_history_can_only_be_imported_as_yourself(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    rows = [{"identifiers": WHO, "owner": BOB, "channel": "email"},
            {"identifiers": {"x": "@example_gita"}, "channel": "x"}]
    out = site.post("/api/import", {"rows": rows, "apply": True}, alice, p)[1]
    assert [r["outcome"] for r in out["rows"]] == ["invalid", "imported"]


# ---- nothing readable at rest, nothing started unsafely

def test_codes_sessions_and_tokens_are_not_stored(site, tmp_path):
    code = site.code_for(ALICE)
    _, _, h = site.post("/auth/login", {"email": ALICE, "code": code})
    cookie = h["Set-Cookie"].split(";")[0]
    token = site.post("/api/tokens", {}, cookie, site.project(cookie))[1]["token"]
    code2 = site.code_for(ALICE)
    raw = b"".join(f.read_bytes() for f in (tmp_path / "data").rglob("*") if f.is_file())
    for secret in (cookie.split("=", 1)[1], token, code2, code2.replace(" ", "")):
        assert secret.encode() not in raw


def test_a_shared_email_server_needs_a_way_to_send_and_a_public_address(tmp_path):
    acc = Accounts(tmp_path / "d")
    with pytest.raises(SystemExit, match="ONEKNOCK_SMTP_URL"):
        make_server(None, "127.0.0.1", 0, shared=True, accounts=acc, public_url="https://knock.example")
    with pytest.raises(SystemExit, match="ONEKNOCK_PUBLIC_URL"):
        make_server(None, "127.0.0.1", 0, shared=True, accounts=acc, mailer=print)


def test_the_first_person_is_added_on_the_server(tmp_path):
    def run(*a):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", "user", *a, "--accounts", str(tmp_path / "d")],
                              env={"PYTHONPATH": SRC}, capture_output=True, text=True, timeout=30)
    assert run("add", "Alice@example.org").returncode == 0
    assert run("list").stdout.split() == [ALICE]
    assert run("add", "nonsense").returncode == 1


def test_an_unread_body_never_becomes_the_next_request(site):
    """Behind a proxy that reuses connections, a refused request's leftover body must not be read as a request."""
    u = urlparse(site.base)
    inner = b"GET /api/health HTTP/1.1\r\nHost: x\r\n\r\n"
    for framing in (b"Content-Length: %d\r\n\r\n" % len(inner) + inner,
                    b"Transfer-Encoding: chunked\r\n\r\n%x\r\n" % len(inner) + inner + b"\r\n0\r\n\r\n"):
        with socket.create_connection((u.hostname, u.port), timeout=1.5) as s:
            s.sendall(b"POST /api/claim HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n" + framing)
            got = b""
            try:
                while chunk := s.recv(65536):       # ends when the server closes, or, when it read the refused
                    got += chunk                    # body and threw it away, when nothing more comes
            except TimeoutError:
                pass
        assert got.count(b"HTTP/1.1 ") == 1 and b"401" in got.split(b"\r\n")[0]


# ---- the hosted service: a public site, limits, and leaving

@pytest.fixture
def hosted(tmp_path, clock):
    s = Site(tmp_path, clock, hosted=True, signup="open", plans=True)
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


def test_a_hosted_server_has_a_front_page_and_the_dashboard_behind_it(hosted, site):
    def page(s, path):
        return _raw(s.base, "GET", path)
    assert b"Start free" in page(hosted, "/")[1] and b'id="signin"' in page(hosted, "/app")[1]
    for path in ("/privacy", "/terms", "/home.css", "/home.js"):
        assert page(hosted, path)[0] == 200
        assert page(site, path)[0] == 404                 # somebody else's server doesn't show our site or our terms
    assert b'id="signin"' in page(site, "/")[1]
    look = {"/base.css", "/doorstep.woff2", "/favicon.svg"}
    for path, more in (("/", {"/home.css", "/home.js", "/door.js"}), ("/privacy", {"/home.css"}), ("/terms", {"/home.css"}),
                       ("/app", {"/style.css", "/door.js", "/scene.js", "/app.js"})):
        assert loaded_by(hosted.base, path) == {path} | look | more
        for link in re.findall(rb'<a\b[^>]*?\shref="(/[^"#]*)"', page(hosted, path)[1]):
            assert page(hosted, link.decode())[0] == 200, (path, link)
    lost = _raw(hosted.base, "GET", "/nothing-here", headers={"Accept": "text/html"})
    assert lost[0] == 404 and b'href="/">Go to OneKnock' in lost[1]             # to the front page, not into the list
    health = json.loads(page(hosted, "/api/health")[1])
    assert health["signup"] == "open" and health["hosted"] and "hosted" not in json.loads(page(site, "/api/health")[1])
    hosted.post("/auth/code", {"email": EVE})
    assert "https://knock.example/app" in hosted.mail[-1][2]


def test_nothing_is_for_sale_on_the_hosted_service(hosted):
    """Only the free tier is offered. The paid one was in the prices, the app, the terms and the server's own answers."""
    for path in ("/", "/app", "/privacy", "/terms", "/home.js", "/app.js", "/api/health"):
        text = re.sub(rb"<[^>]*>", b" ", _raw(hosted.base, "GET", path)[1]).decode()
        assert not re.search(r"\$\s?[1-9]|(?i:\bTeam plan|paid plan|upgrade|check ?out|refund|payment)", text), path
    front = _raw(hosted.base, "GET", "/")[1].decode()
    assert re.findall(r'class="price">([^<]*)<', front) == ["$0", "$0"]             # ours, and a server of your own


def test_the_hosted_service_has_limits_which_whoever_runs_it_can_lift(hosted):
    alice = hosted.sign_in(ALICE)
    p = hosted.project(alice)
    status, body, _ = hosted.post("/api/projects", {"name": "Second"}, alice)
    assert status == 403 and body["error"].startswith("you can own one project; write to ")
    for i in range(2):
        assert hosted.post("/api/members", {"email": f"p{i}@example.org"}, alice, p)[0] == 200
    status, body, _ = hosted.post("/api/members", {"email": BOB}, alice, p)
    assert status == 403 and body["error"].startswith("a project can have 3 people; write to ")
    assert hosted.get("/api/me", alice)[1]["plan"] == "free"
    hosted.acc.set_plan(ALICE, "team")
    assert hosted.get("/api/me", alice)[1]["plan"] == "team"
    assert hosted.post("/api/members", {"email": BOB}, alice, p)[0] == 200
    assert hosted.post("/api/projects", {"name": "Second"}, alice)[0] == 200
    with pytest.raises(Invalid):
        hosted.acc.set_plan(ALICE, "gold")
    with pytest.raises(Invalid):
        hosted.acc.set_plan("nobody@example.org", "team")


def test_your_own_server_has_no_plans(site):
    alice = site.sign_in(ALICE)
    site.project(alice), site.project(alice, "Second")
    assert "plan" not in site.get("/api/me", alice)[1]


def test_deleting_a_project_removes_its_list(site, tmp_path):
    alice = site.sign_in(ALICE)
    p, keep = site.project(alice, "Launch"), site.project(alice, "Keep")
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    token = site.post("/api/tokens", {}, alice, p)[1]["token"]
    site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)
    assert site.post("/api/projects/delete", {"name": "Launch"}, bob, p)[0] == 403
    assert site.post("/api/projects/delete", {"name": "Lunch"}, alice, p)[0] == 400        # typed to confirm
    assert site.post("/api/projects/delete", {"name": "Launch"}, project=p, Authorization="Bearer " + token)[0] == 403
    assert site.post("/api/projects/delete", {"name": "Launch"}, alice, p)[0] == 200
    assert [f.name for f in (tmp_path / "data/projects").iterdir() if p in f.name] == []
    assert site.get("/api/people", alice, p)[0] == 404 and site.get("/api/people", bob, p)[0] == 404
    assert [x["id"] for x in site.get("/api/me", alice)[1]["projects"]] == [keep]
    with pytest.raises(ClientError, match="token"):
        Client(site.base, token=token).stats()


def test_a_person_can_be_removed_entirely(site):
    alice = site.sign_in(ALICE)
    mine = site.project(alice, "Mine")
    site.acc.add_user(BOB)
    bob = site.sign_in(BOB)
    theirs = site.project(bob, "Bob's")
    site.post("/api/members", {"email": ALICE}, bob, theirs)
    site.acc.remove_user(ALICE)
    assert site.get("/api/me", alice)[0] == 401 and site.acc.users() == [BOB]
    assert [m["email"] for m in site.get("/api/members", bob, theirs)[1]["members"]] == [BOB]
    assert not (site.acc.folder / "projects" / f"{mine}.db").exists()


def test_the_whole_server_sends_only_so_many_codes(hosted, monkeypatch):
    monkeypatch.setattr("oneknock.accounts.CODES_IN_ALL", 3)
    assert "signups" not in hosted.get("/api/health")[1]
    got = [hosted.post("/auth/code", {"email": f"p{i}@example.org"})[0] for i in range(4)]
    # the fourth is answered like the others, or the answer would tell an account from a stranger; no code goes out,
    # and every visitor alike is told that sign-ups are paused
    assert got == [200, 200, 200, 200] and [m[0] for m in hosted.mail] == ["p0@example.org", "p1@example.org", "p2@example.org"]
    assert hosted.get("/api/health")[1]["signups"] == "paused"


# ---- strangers can sign up, so they must not be able to spoil it for everybody else

def test_a_flood_of_sign_ups_does_not_lock_members_out(hosted, monkeypatch):
    monkeypatch.setattr("oneknock.accounts.CODES_IN_ALL", 3)
    for i in range(3):
        assert hosted.post("/auth/code", {"email": f"p{i}@example.org"}, **{"X-Forwarded-For": f"203.0.113.{i}"})[0] == 200
    assert hosted.post("/auth/code", {"email": "p9@example.org"})[0] == 200 and len(hosted.mail) == 3     # nothing sent
    assert hosted.sign_in(ALICE)


def test_one_ipv6_network_counts_as_one_visitor(hosted, monkeypatch):
    monkeypatch.setattr("oneknock.accounts.CODES_PER_IP", 2)
    def ask(i, ip):
        return hosted.post("/auth/code", {"email": f"p{i}@example.org"}, **{"X-Forwarded-For": ip})[0]
    assert [ask(1, "2001:db8:1:2::1"), ask(2, "2001:db8:1:2::2"), ask(3, "2001:db8:1:2:ffff::3")] == [200, 200, 429]
    assert ask(4, "2001:db8:1:3::1") == 200


def test_a_hosted_project_cannot_fill_the_disk(hosted, site, monkeypatch):
    monkeypatch.setattr("oneknock.accounts.MAX_PROJECT_BYTES", 1)
    alice = hosted.sign_in(ALICE)
    p = hosted.project(alice)
    status, body, _ = hosted.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)
    assert status == 507 and "full" in body["error"]            # no room, which is not a mistake in what was typed
    assert hosted.post("/api/suppress", {"identifiers": WHO}, alice, p)[0] == 200          # stop always works
    assert hosted.get("/api/people", alice, p)[0] == 200
    # and so does a disk that is nearly full, whoever filled it: no new project, no new claim, with the reason
    monkeypatch.setattr("oneknock.accounts.MAX_PROJECT_BYTES", 100 * 1024 * 1024)
    monkeypatch.setattr("oneknock.registry.MIN_FREE_BYTES", 1 << 62)
    carol = hosted.sign_in("carol@example.org")
    status, body, _ = hosted.post("/api/projects", {"name": "No room"}, carol)
    assert status == 507 and "disk is nearly full" in body["error"]
    monkeypatch.setattr("oneknock.registry.MIN_FREE_BYTES", 1)
    alice = site.sign_in(ALICE)
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, site.project(alice))[0] == 200


def test_a_removed_person_is_not_named_in_other_peoples_projects(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    pid = site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, bob, p)[1]["person"]["person_id"]
    site.post("/api/sent", {"person_id": pid}, bob, p)
    site.acc.remove_user(BOB)
    assert site.get("/api/people", alice, p)[1]["people"][0]["owner"] == "former member"
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "x"}, alice, p)[1]["outcome"] == "taken"
    reg = site.acc.registry({"id": p})
    with reg._tx(write=False) as c:
        assert BOB not in "\n".join(c.iterdump())


def test_a_stalled_connection_is_dropped():
    from oneknock.server import Handler
    assert Handler.timeout


def test_a_database_from_before_plans_gains_the_column_on_the_next_start(tmp_path):
    """CREATE TABLE IF NOT EXISTS adds no column to a table that is already there."""
    import sqlite3
    folder = tmp_path / "data"
    (folder / "projects").mkdir(parents=True)
    old = sqlite3.connect(folder / "accounts.db")
    old.execute("CREATE TABLE users(email TEXT PRIMARY KEY, created_at REAL NOT NULL)")
    old.execute("INSERT INTO users VALUES (?, 1)", (ALICE,))
    old.commit()
    old.close()
    acc = Accounts(folder, plans=True)
    assert acc.plan(ALICE) == "free"
    acc.set_plan(ALICE, "team")
    assert acc.plan(ALICE) == "team" and acc.plan(acc.add_user(BOB)) == "free"
    assert Accounts(folder, plans=True).plan(ALICE) == "team"          # and starting again changes nothing


def _user(folder, *args):
    return subprocess.run([sys.executable, "-m", "oneknock.cli", "user", *args, "--accounts", str(folder)],
                          capture_output=True, text=True, env={"PYTHONPATH": SRC, "PATH": ""})


def test_removing_a_person_from_the_command_line_needs_a_yes_and_a_real_address(site):
    alice = site.sign_in(ALICE)
    mine = site.project(alice, "Launch list")
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, mine)[0] == 200
    folder = site.acc.folder
    typo = _user(folder, "remove", "alcie@example.org", "--yes")
    assert typo.returncode == 1 and "nobody with the address alcie@example.org" in typo.stderr
    asked = _user(folder, "remove", ALICE)
    assert asked.returncode == 1 and "Launch list" in asked.stdout and "Nothing has been removed" in asked.stdout
    assert site.acc.users() == [ALICE] and (folder / "projects" / f"{mine}.db").exists()
    done = _user(folder, "remove", ALICE.upper(), "--yes")
    assert done.returncode == 0 and "is gone" in done.stdout
    assert site.acc.users() == [] and not (folder / "projects" / f"{mine}.db").exists()


def test_a_file_imported_in_the_dashboard_is_recorded_under_the_person_signed_in(site):
    import base64
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    text = ("email,owner\nasha.rao@example.org,\nben.okoro@example.org,Alice@Example.org\n"
            f"chen.wei@example.org,{BOB}\n")
    body = {"file": base64.b64encode(text.encode()).decode(), "channel": "email", "apply": True}
    code, out, _ = site.post("/api/import/csv", body, alice, p)
    assert code == 200 and [r["outcome"] for r in out["rows"]] == ["imported", "imported", "invalid"]
    assert "only import your own history" in out["rows"][2]["reason"]
    owners = {x["owner"] for x in site.get("/api/people", alice, p)[1]["people"]}
    assert owners == {ALICE}
    assert site.post("/api/import/csv", body)[0] == 401                       # nobody signed in


def test_another_sites_odd_cookie_does_not_sign_anybody_out(site):
    """Cookies set for the parent domain reach the registry's subdomain too, in any order and with any value."""
    alice = site.sign_in(ALICE)
    for others in ("theme=dark; {}", "note=a b; {}", 'prefs={{"a":1,"b":2}}; {}', "name=Jos\u00e9; {}".encode().decode("latin-1"),
                   "flag; {}", '{}; prefs={{"a":1}}', "=; ; {};", "x=1;{}"):
        code, me = site.get("/api/me", others.format(alice))
        assert code == 200 and me["operator"] == ALICE, others
    name = alice.split("=")[0]
    for wrong in (f"x{name}=abc", f"{name}x=abc; other=1", f"{name}=wrong", name, ""):
        assert site.get("/api/me", wrong)[0] == 401, wrong


def test_an_empty_listen_address_is_refused_not_taken_for_every_interface(tmp_path):
    from oneknock.registry import Registry
    reg = Registry(tmp_path / "r.db")
    reg.add_operator("alice")
    for host in ("", "  "):
        with pytest.raises(SystemExit, match="--host is empty"):
            make_server(reg, host, 0, behind_tls=True)


def test_a_shared_server_with_nobody_registered_never_calls_itself_open(tmp_path):
    from oneknock.registry import Registry
    reg = Registry(tmp_path / "r.db")
    reg.add_operator("alice")
    httpd = make_server(reg, "127.0.0.1", 0, shared=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        reg.remove_operator("alice")
        assert json.loads(_raw(base, "GET", "/api/health")[1])["auth"] == "token"
        assert _raw(base, "GET", "/api/me", headers={"X-OneKnock-Operator": "alice"})[0] == 503
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_accounts_refuse_another_pepper_at_the_start(tmp_path):
    from oneknock.registry import WrongPepper
    acc = Accounts(tmp_path / "data", pepper="one")
    project = acc.new_project(acc.add_user(ALICE), "List")
    acc.registry(project).claim(ALICE, WHO, "email")
    for wrong in ("two", None):
        with pytest.raises(WrongPepper):
            Accounts(tmp_path / "data", pepper=wrong)
    again = Accounts(tmp_path / "data", pepper="one")
    assert again.registry(again.project(ALICE, project["id"])).check(WHO, viewer=BOB)["verdict"] == "taken"
    started = subprocess.run([sys.executable, "-m", "oneknock.cli", "serve", "--accounts", str(tmp_path / "data"),
                              "--port", "0"], capture_output=True, text=True, timeout=30,
                             env={"PYTHONPATH": SRC, "PATH": "", "ONEKNOCK_PEPPER": "two"})
    assert started.returncode == 1 and "different ONEKNOCK_PEPPER" in started.stderr


def test_the_sign_in_page_is_told_when_emails_are_failing(tmp_path, clock):
    s = Site(tmp_path, clock)

    def broken(*_):
        raise ConnectionRefusedError(61, "Connection refused")
    def bounced(*_):
        import smtplib
        raise smtplib.SMTPRecipientsRefused({"x@example.org": (550, b"no such user")})
    assert "mail" not in s.get("/api/health")[1]
    working, s.httpd.mailer = s.httpd.mailer, bounced
    assert s.post("/auth/code", {"email": ALICE})[0] == 200
    assert "mail" not in s.get("/api/health")[1]                     # one address refusing mail says nothing of the rest
    s.httpd.mailer = broken
    assert s.post("/auth/code", {"email": ALICE})[0] == 200          # the answer itself gives nothing away
    assert s.get("/api/health")[1]["mail"] == "failing"
    s.httpd.mailer = working
    s.code_for(ALICE)
    # An email going out does not unsay it: set by one failure and cleared by the next success, the flag told
    # whoever watched it which addresses the server writes to. It passes with time.
    assert s.get("/api/health")[1]["mail"] == "failing"
    s.httpd.mail_failed -= 301
    assert "mail" not in s.get("/api/health")[1]
    s.httpd.shutdown()


def test_upkeep_commands_work_on_what_is_there_and_never_make_an_empty_file(tmp_path):
    site = Site(tmp_path, None)                 # the real clock: the commands below run as their own processes

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], capture_output=True, text=True, timeout=30,
                              cwd=tmp_path, env={"PYTHONPATH": SRC, "PATH": ""})
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email", "label": "Asha Rao"}, alice, p)[0] == 200
    folder = site.acc.folder
    # the way the docs wrote it, in a sign-in server's folder: it used to make ./oneknock.db and report "scrubbed 0"
    missing = cli("scrub", "--days", "0")
    assert missing.returncode == 1 and "--accounts" in missing.stderr and not (tmp_path / "oneknock.db").exists()
    wrong = cli("scrub", "--days", "0", "--db", str(folder / "accounts.db"))
    assert wrong.returncode == 1 and "not a OneKnock registry" in wrong.stderr
    assert cli("operator", "list").returncode == 1 and not (tmp_path / "oneknock.db").exists()
    assert cli("user", "list", "--accounts", str(tmp_path / "typo")).returncode == 1 and not (tmp_path / "typo").exists()
    assert site.get("/api/people", alice, p)[1]["people"][0]["label"] == "Asha Rao"
    done = cli("scrub", "--days", "0", "--accounts", str(folder))
    assert done.returncode == 0 and "scrubbed 1 records in 1 project(s)" in done.stdout
    assert site.get("/api/people", alice, p)[1]["people"][0]["label"] is None
    code = cli("user", "code", ALICE, "--accounts", str(folder))
    got = re.search(r"\b(\d{4} \d{4} \d{4})\b", code.stdout)
    assert code.returncode == 0 and got and site.post("/auth/login", {"email": ALICE, "code": got.group(1)})[0] == 200
    assert cli("user", "code", EVE, "--accounts", str(folder)).returncode == 1          # nobody added her
    site.httpd.shutdown()


def test_starting_beside_a_registry_from_before_sign_in_says_it_is_not_used(tmp_path):
    from oneknock.registry import Registry
    folder = tmp_path / "data"
    folder.mkdir()
    Registry(folder / "registry.db").claim("alice", WHO, "email")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    p = subprocess.Popen([sys.executable, "-m", "oneknock.cli", "serve", "--accounts", str(folder), "--port", str(port)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PYTHONPATH": SRC, "PATH": ""})
    try:
        assert "email sign-in" in p.stdout.readline()
    finally:
        p.terminate()
    assert "holds 1 people from before email sign-in and is NOT used" in p.communicate(timeout=10)[1]


def test_a_deleted_projects_list_is_never_made_again(site):
    """A request can be holding the project a moment after its owner deletes it. It used to leave a new file behind,
    sometimes a whole list with a claim granted after the deletion."""
    from oneknock.registry import Gone
    alice = site.sign_in(ALICE)
    p = site.project(alice, "Launch")
    project = site.acc.project(ALICE, p)
    held = site.acc.registry(project)                    # what a request already under way is holding
    assert held.claim(ALICE, WHO, "email")["outcome"] == "granted"
    folder = site.acc.folder / "projects"
    assert (folder / f"{p}.db").exists()
    site.acc.delete_project(project, "Launch")
    for late in (lambda: held.claim(ALICE, {"email": "ben.okoro@example.org"}, "email"),
                 lambda: held.check(WHO, viewer=ALICE), lambda: held.people(), lambda: held.stats(),
                 lambda: site.acc.registry(project)):
        with pytest.raises(Gone):
            late()
    assert list(folder.iterdir()) == []
    assert site.get("/api/people", alice, p)[0] == 404


def test_a_list_whose_file_is_lost_is_reported_not_replaced_by_an_empty_one(site):
    """After a bad restore the people in it would all have read as free, with nothing to show anything was wrong."""
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)[0] == 200
    site.acc._open.clear()                               # as after a restart
    for f in (site.acc.folder / "projects").iterdir():
        f.unlink()
    code, out = site.get("/api/people", alice, p)
    assert code == 404 and "missing on the server" in out["error"]
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)[0] == 404
    assert list((site.acc.folder / "projects").iterdir()) == []
    mine = site.project(alice, "A new one")              # making a project still makes its list
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, mine)[0] == 200


# ---- what a request may do is decided when its body arrives, not when it began

def _held(site, path, body, **headers):
    """Open a request, send its headers and stop: the body goes later, when `finish()` is called."""
    u = urlparse(site.base)
    raw = json.dumps(body).encode()
    s = socket.create_connection((u.hostname, u.port), timeout=10)
    head = f"POST {path} HTTP/1.1\r\nHost: {u.netloc}\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n"
    s.sendall((head + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n").encode())

    def finish():
        s.sendall(raw)
        got = b""
        while b"\r\n\r\n" not in got:
            got += s.recv(65536)
        s.close()
        return int(got.split()[1])
    return finish


def test_somebody_removed_while_their_request_waits_does_not_get_it_through(site):
    """Who was asking used to be settled before the body was read, and the body can come whenever the sender likes:
    a removed member finished a claim, an import, even a new token, minutes after losing access."""
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    token = site.post("/api/tokens", {"label": "bob's agent"}, bob, p)[1]["token"]
    as_bob = {"Cookie": bob, "X-OneKnock-Project": p}
    waiting = [_held(site, "/api/claim", {"identifiers": WHO, "channel": "email"}, **as_bob),
               _held(site, "/api/import", {"rows": [{"identifiers": {"x": "@example_gita"}, "channel": "x"}],
                                           "apply": True}, **as_bob),
               _held(site, "/api/tokens", {"label": "made after leaving"}, **as_bob),
               _held(site, "/api/suppress", {"identifiers": WHO}, Authorization="Bearer " + token)]
    assert site.post("/api/members/remove", {"email": BOB}, alice, p)[0] == 200
    assert [finish() for finish in waiting] == [404, 404, 404, 401]
    assert site.get("/api/stats", alice, p)[1]["people"] == 0
    site.post("/api/members", {"email": BOB}, alice, p)                       # back in: nothing old came back with him
    assert site.get("/api/tokens", bob, p)[1]["tokens"] == []


def test_an_agent_reaches_outreach_and_nothing_about_the_team(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    token = site.post("/api/tokens", {"label": "x"}, alice, p)[1]["token"]
    agent = {"Authorization": "Bearer " + token}
    assert _raw(site.base, "GET", "/api/members", headers=agent)[0] == 404
    assert _raw(site.base, "GET", "/api/tokens", headers=agent)[0] == 404
    assert json.loads(_raw(site.base, "GET", "/api/me", headers=agent)[1])["operator"] == ALICE
    # a password gate in front of the site adds its own Authorization header: that is not an agent token
    gate = {"Cookie": alice, "X-OneKnock-Project": p, "Authorization": "Basic dXNlcjpwYXNz"}
    assert _raw(site.base, "GET", "/api/members", headers=gate)[0] == 200
    assert site.post("/api/tokens", {"label": "made behind the gate"}, alice, p, Authorization="Basic dXNlcjpwYXNz")[0] == 200
    assert site.post("/api/tokens", {"label": "an agent can't"}, None, p, **agent)[0] == 403
    for wrong in (True, 1.0, "1", 10 ** 30, None):
        assert site.post("/api/tokens/revoke", {"id": wrong}, alice, p)[0] == 404, wrong
    assert len(site.get("/api/tokens", alice, p)[1]["tokens"]) == 2


def test_a_projects_owner_can_free_a_claim_its_holder_left_behind(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    one = site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, bob, p)[1]["person"]["person_id"]
    two = site.post("/api/claim", {"identifiers": {"x": "@example_gita"}, "channel": "x"}, alice, p)[1]["person"]["person_id"]
    assert site.post("/api/release", {"person_id": two}, bob, p)[1]["outcome"] == "not_yours"       # a member can't
    site.post("/api/members/remove", {"email": BOB}, alice, p)
    assert site.post("/api/release", {"person_id": one}, alice, p)[1]["outcome"] == "released"
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "email"}, alice, p)[1]["outcome"] == "granted"
    site.post("/api/sent", {"person_id": one}, alice, p)
    site.post("/api/members", {"email": BOB}, alice, p)
    assert site.post("/api/release", {"person_id": one}, alice, p)[1]["outcome"] == "already_sent"   # never a message


def test_switches_in_the_environment_mean_what_they_say(monkeypatch):
    from oneknock import cli
    for value, want in (("", False), ("0", False), ("false", False), ("No", False), ("off", False), ("1", True),
                        ("true", True), ("YES", True)):
        monkeypatch.setenv("ONEKNOCK_HOSTED", value)
        assert cli._on("ONEKNOCK_HOSTED") is want, value
    monkeypatch.setenv("ONEKNOCK_HOSTED", "maybe")
    with pytest.raises(SystemExit, match="must be 1 or 0"):
        cli._on("ONEKNOCK_HOSTED")


def test_a_new_shared_server_needs_a_pepper_and_one_already_running_without_is_not_pushed_into_adding_one(tmp_path):
    def serve(folder, **env):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", "serve", "--accounts", str(folder), "--shared",
                               "--port", "0"], capture_output=True, text=True, timeout=30,
                              env={"PYTHONPATH": SRC, "PATH": "", **env})
    new = serve(tmp_path / "new")
    assert new.returncode != 0 and "before the first start" in new.stderr and not (tmp_path / "new").exists()
    # Lists made without a pepper: adding one now would make everybody in them read as free. So it is not demanded.
    Accounts(tmp_path / "old").add_user(ALICE)
    old = serve(tmp_path / "old")
    assert "Do NOT add a pepper now" in old.stderr and "ONEKNOCK_SMTP_URL" in old.stderr     # on to the next setting
    added = serve(tmp_path / "old", ONEKNOCK_PEPPER="added later")
    assert added.returncode != 0 and "made with a different ONEKNOCK_PEPPER" in added.stderr     # and adding one is refused


def test_without_a_pepper_sign_in_codes_are_hashed_with_a_secret_kept_outside_the_database(tmp_path, clock):
    """Eight digits under a bare hash are worked out in minutes by anyone holding a copy of the database file."""
    import hashlib
    import hmac as hmaclib
    import sqlite3
    acc = Accounts(tmp_path / "d", clock=clock)
    acc.add_user(ALICE)
    code = acc.new_code(ALICE, "console").replace(" ", "")
    key = (tmp_path / "d" / "codes.key")
    assert key.exists() and oct(key.stat().st_mode & 0o777) == "0o600" and len(key.read_text()) == 64
    stored = sqlite3.connect(tmp_path / "d" / "accounts.db").execute("SELECT hash FROM pending").fetchone()[0]
    bare = hmaclib.new(b"", f"code:{ALICE}:{code}".encode(), hashlib.sha256).hexdigest()
    assert stored != bare and key.read_text() not in (tmp_path / "d" / "accounts.db").read_bytes().decode("latin-1")
    again = Accounts(tmp_path / "d", clock=clock)                # a restart reads the same secret: the code still works
    assert again.sign_in(ALICE, code)
    with_pepper = Accounts(tmp_path / "p", pepper="set", clock=clock)
    with_pepper.add_user(ALICE)
    assert not (tmp_path / "p" / "codes.key").exists()           # a pepper is the key; no second secret is kept


# ---- a sign-in code belongs to the browser that asked for it

def test_nobody_else_can_use_up_or_replace_the_code_somebody_is_waiting_for(site):
    """Anyone who knew an address could spend its code's five tries on wrong guesses, or replace the code by asking
    for another. The person could then never sign in, and nothing told them why."""
    good = site.code_for(ALICE)
    mine = site.asked
    assert "__Host-oneknock-ask=" in mine
    for _ in range(7):                                            # somebody else guessing, with no mark of their own
        out = site.post("/auth/login", {"email": ALICE, "code": "0000 0000"}, cookie="")
        assert out[0] == 401 and "hasn't asked" in out[1]["error"]
    assert site.post("/auth/login", {"email": EVE, "code": "0000 0000"}, cookie="")[1] == out[1]      # whoever it is for
    other = site.post("/auth/code", {"email": ALICE}, cookie="")                         # ...then asking for a code
    theirs = other[2]["Set-Cookie"].split(";")[0]
    assert other[0] == 200 and theirs != mine
    for part in ("Max-Age=600", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
        assert part in other[2]["Set-Cookie"]
    for _ in range(5):
        assert site.post("/auth/login", {"email": ALICE, "code": "0000 0000"}, cookie=theirs)[0] == 401
    refused = site.post("/auth/login", {"email": ALICE, "code": good}, cookie=theirs)    # right code, wrong browser
    assert refused[0] == 401 and "another browser" in refused[1]["error"]
    assert site.post("/auth/login", {"email": ALICE, "code": good}, cookie=mine)[0] == 200
    assert site.post("/auth/login", {"email": ALICE, "code": good}, cookie=mine)[0] == 401          # still only once
    # asking again from the same browser replaces that browser's code, and keeps its mark
    first = site.code_for(ALICE)
    second = site.code_for(ALICE)
    assert site.asked == mine
    assert site.post("/auth/login", {"email": ALICE, "code": first})[0] == (200 if first == second else 401)


def test_what_cannot_be_a_code_is_not_a_try_and_a_visitor_gets_only_so_many_wrong_ones(site, clock):
    good = site.code_for(ALICE)
    for junk in (12345678, None, "", "abc", "1234 567", "1234 56789", "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668",
                 "1234\ud800678", ["12345678"], {"a": 1}, True):
        assert site.post("/auth/login", {"email": ALICE, "code": junk})[0] == 401, junk
    assert site.post("/auth/login", {"email": ALICE, "code": good})[0] == 200          # none of those was a try
    noisy, quiet = {"X-Forwarded-For": "203.0.113.9"}, {"X-Forwarded-For": "203.0.113.10"}
    for _ in range(30):
        assert site.post("/auth/login", {"email": ALICE, "code": "0000 0000"}, **noisy)[0] == 401
    code, out, _ = site.post("/auth/login", {"email": ALICE, "code": "0000 0000"}, **noisy)
    assert code == 429 and "wrong codes" in out["error"]
    good = site.code_for(ALICE)
    assert site.post("/auth/login", {"email": ALICE, "code": good}, **noisy)[0] == 429     # even the right one, for now
    assert site.post("/auth/login", {"email": ALICE, "code": good}, **quiet)[0] == 200     # nobody else is held up
    clock.forward(1.1)
    assert site.post("/auth/login", {"email": ALICE, "code": "0000 0000"}, **noisy)[0] == 401


def test_a_code_made_on_the_server_works_in_any_browser_and_cannot_be_spoiled(site):
    """`oneknock user code` is the way in when an email doesn't arrive, or when a stranger has used up the address's
    codes for the hour. It went through the same limit, and five wrong guesses from anybody used it up."""
    for _ in range(5):
        site.post("/auth/code", {"email": ALICE}, cookie="")            # a stranger uses up the hour's codes
    assert site.post("/auth/code", {"email": ALICE}, cookie="")[0] == 429
    printed = site.acc.new_code(ALICE, "", "console")                   # what `oneknock user code` does: no limit
    assert re.fullmatch(r"\d{4} \d{4} \d{4}", printed)
    for _ in range(8):                                                  # ...and guesses at it, which use nothing up
        out = site.post("/auth/login", {"email": ALICE, "code": "0000 0000 0000"}, cookie="")
        assert out[0] == 401 and "whoever runs the server" in out[1]["error"]
    assert site.post("/auth/login", {"email": ALICE, "code": printed[:9]}, cookie="")[0] == 401     # not as a short code
    assert site.post("/auth/login", {"email": ALICE, "code": printed}, cookie="")[0] == 200
    assert site.post("/auth/login", {"email": ALICE, "code": printed}, cookie="")[0] == 401          # once
    again = site.acc.new_code(ALICE, "", "console")
    assert site.post("/auth/login", {"email": ALICE, "code": again})[0] == 200          # in a browser that asked before, too


def test_a_browser_that_signed_in_before_keeps_its_own_allowance_of_codes(site):
    """Five codes an hour go to one address, whoever asks. So anybody who knew an address could ask five times an
    hour and its owner was told "too many requests" for as long as that went on."""
    cookie = site.sign_in(ALICE)
    known = [c.split(";")[0] for c in site.last["Set-Cookies"] if "-known=" in c][0]
    for part in ("Max-Age=34560000", "HttpOnly", "Secure", "SameSite=Strict"):
        assert part in [c for c in site.last["Set-Cookies"] if "-known=" in c][0]
    assert ALICE not in known and site.get("/api/me", cookie)[0] == 200
    for _ in range(4):                                                  # a stranger, with no such cookie
        assert site.post("/auth/code", {"email": ALICE}, cookie="")[0] == 200
    out = site.post("/auth/code", {"email": ALICE}, cookie="")
    assert out[0] == 429 and "whoever runs the server" in out[1]["error"]
    assert site.post("/auth/code", {"email": ALICE}, cookie=known)[0] == 200            # her own browser still gets one
    assert site.post("/auth/code", {"email": BOB}, cookie=known)[0] == 200              # the mark is for her address only:
    for _ in range(5):
        site.post("/auth/code", {"email": "eve@example.org"}, cookie="")
    assert site.post("/auth/code", {"email": "eve@example.org"}, cookie=known)[0] == 429     # it opens nothing for another
    assert site.post("/auth/code", {"email": ALICE}, cookie="oneknock-known=" + "0" * 64)[0] == 429     # nor does a made-up one


def test_the_cap_on_new_sign_ups_is_a_setting_and_the_server_says_when_it_is_reached(tmp_path, clock, capsys, monkeypatch):
    s = Site(tmp_path, clock, signup="open", signups_per_hour=2)
    for who in ("one@example.org", "two@example.org"):
        assert s.post("/auth/code", {"email": who})[0] == 200
    assert s.post("/auth/code", {"email": "three@example.org"})[0] == 200 and len(s.mail) == 2      # answered alike, not sent
    assert s.get("/api/health")[1]["signups"] == "paused"
    assert s.post("/auth/code", {"email": ALICE})[0] == 200 and s.mail[-1][0] == ALICE     # somebody already here gets hers
    assert capsys.readouterr().err.count("ONEKNOCK_SIGNUPS_PER_HOUR") == 1
    assert s.post("/auth/code", {"email": "four@example.org"})[0] == 200 and len(s.mail) == 3
    assert capsys.readouterr().err == ""                              # said once, not on every refusal
    clock.forward(1.1)
    assert "signups" not in s.get("/api/health")[1]
    s.httpd.shutdown(), s.httpd.server_close()
    from oneknock import cli

    class Args:
        accounts = str(tmp_path / "other")
    for bad in ("0", "many", "-5", "1.5"):
        monkeypatch.setenv("ONEKNOCK_SIGNUPS_PER_HOUR", bad)
        with pytest.raises(SystemExit, match="whole number"):
            cli._accounts(Args)
    monkeypatch.setenv("ONEKNOCK_SIGNUPS_PER_HOUR", "40")
    assert cli._accounts(Args).signups_per_hour == 40


def test_a_database_from_before_codes_belonged_to_a_browser_still_opens(tmp_path, clock):
    import sqlite3
    folder = tmp_path / "data"
    Accounts(folder, clock=clock).add_user(ALICE)
    c = sqlite3.connect(folder / "accounts.db")
    c.executescript("DROP TABLE pending; CREATE TABLE codes(email TEXT PRIMARY KEY, hash TEXT NOT NULL, "
                    "expires_at REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0); "
                    "INSERT INTO codes VALUES ('alice@example.org', 'x', 9e12, 0);")
    c.commit(), c.close()
    acc = Accounts(folder, clock=clock)
    code = acc.new_code(ALICE, "console")
    assert acc.sign_in(ALICE, code) and acc.users() == [ALICE]


def test_on_one_machine_a_code_is_not_tied_to_a_browser(tmp_path, clock):
    """The page may be open at localhost while the printed link says 127.0.0.1: two sites to a browser, one server."""
    acc = Accounts(tmp_path / "data", clock=clock)
    acc.add_user(ALICE)
    sent = []
    httpd = make_server(None, "127.0.0.1", 0, accounts=acc, mailer=lambda *m: sent.append(m))
    httpd.mail_in_background = False
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        h = {"Content-Type": "application/json"}
        code, _, got = _raw(base, "POST", "/auth/code", {"email": ALICE}, h)
        assert code == 200 and "Set-Cookie" not in got
        typed = re.search(r"\b(\d{4} \d{4})\b", sent[-1][2]).group(1)
        code, _, got = _raw(base, "POST", "/auth/login", {"email": ALICE, "code": typed},
                            {**h, "Host": f"localhost:{httpd.server_address[1]}"})
        assert code == 200 and got["Set-Cookie"].startswith("oneknock=")
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---- a project changes hands, and its people take their list with them

def test_an_owner_hands_the_project_to_somebody_in_it(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    bob = site.sign_in(BOB)
    assert site.post("/api/members/owner", {"email": ALICE}, bob, p)[0] == 403                 # not his to give
    assert site.post("/api/members/owner", {"email": EVE}, alice, p)[0] == 404                 # she isn't in it
    assert site.post("/api/members/owner", {"email": ALICE}, alice, p)[0] == 400               # already hers
    assert site.post("/api/members/owner", {"email": BOB}, alice, p)[0] == 200
    roles = {m["email"]: m["role"] for m in site.get("/api/members", bob, p)[1]["members"]}
    assert roles == {BOB: "owner", ALICE: "member"}
    assert site.get("/api/me", alice)[1]["projects"][0] | {"role": "member", "owner": BOB} == site.get("/api/me", alice)[1]["projects"][0]
    assert site.post("/api/members", {"email": EVE}, alice, p)[0] == 403                       # no longer the owner
    assert site.post("/api/members", {"email": EVE}, bob, p)[0] == 200
    assert site.post("/api/members/remove", {"email": ALICE}, alice, p)[0] == 200              # and she can leave now
    token = site.post("/api/tokens", {"label": "x"}, bob, p)[1]["token"]
    assert site.post("/api/members/owner", {"email": EVE}, None, p, Authorization="Bearer " + token)[0] == 403


def test_on_the_hosted_service_a_project_goes_only_to_an_account_with_room_for_it(hosted):
    alice = hosted.sign_in(ALICE)
    hosted.acc.set_plan(ALICE, "team")
    p = hosted.project(alice)
    for who in (BOB, EVE, "dan@example.org"):
        assert hosted.post("/api/members", {"email": who}, alice, p)[0] == 200
    code, out, _ = hosted.post("/api/members/owner", {"email": BOB}, alice, p)                 # free: three people
    assert code == 403 and "room" in out["error"]
    hosted.acc.set_plan(BOB, "team")
    assert hosted.post("/api/members/owner", {"email": BOB}, alice, p)[0] == 200


def test_whoever_runs_the_server_can_list_projects_and_give_one_a_new_owner(tmp_path):
    site = Site(tmp_path, None)

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], capture_output=True, text=True, timeout=30,
                              cwd=tmp_path, env={"PYTHONPATH": SRC, "PATH": ""})
    folder = str(site.acc.folder)
    assert cli("project", "list", "--accounts", folder).stdout.strip() == "(no projects yet)"
    alice = site.sign_in(ALICE)
    p = site.project(alice, "Spring outreach")
    listed = cli("project", "list", "--accounts", folder)
    assert listed.returncode == 0 and p in listed.stdout and ALICE in listed.stdout and "Spring outreach" in listed.stdout
    # the owner has left and nobody can sign in as her: the project goes to somebody who was never in it
    moved = cli("project", "owner", p, "Carol@Example.org", "--accounts", folder)
    assert moved.returncode == 0 and "carol@example.org now owns" in moved.stdout and ALICE in moved.stdout
    carol = site.sign_in("carol@example.org")
    roles = {m["email"]: m["role"] for m in site.get("/api/members", carol, p)[1]["members"]}
    assert roles == {"carol@example.org": "owner", ALICE: "member"}
    wrong = cli("project", "owner", "nosuchproject", BOB, "--accounts", folder)
    assert wrong.returncode == 1 and "no project with that id" in wrong.stderr
    assert cli("project", "owner", p, "--accounts", folder).returncode == 1
    assert cli("project", "list", "--accounts", str(tmp_path / "typo")).returncode == 1
    site.httpd.shutdown()


def test_people_download_their_list_and_an_agent_cannot(site):
    alice = site.sign_in(ALICE)
    p = site.project(alice, "Spring / outreach: été")
    site.post("/api/claim", {"identifiers": WHO, "channel": "email", "label": "Asha Rao"}, alice, p)
    code, data, headers = _raw(site.base, "GET", "/api/export", headers={"Cookie": alice, "X-OneKnock-Project": p})
    assert code == 200 and "Asha Rao" in data.decode("utf-8-sig") and "asha.rao@" not in data.decode("utf-8-sig")
    assert re.fullmatch(r'attachment; filename="oneknock-Spring-outreach-t-\d{4}-\d\d-\d\d\.csv"',
                        headers["Content-Disposition"])
    token = site.post("/api/tokens", {"label": "x"}, alice, p)[1]["token"]
    code, data, _ = _raw(site.base, "GET", "/api/export", headers={"Authorization": "Bearer " + token})
    assert code == 403 and b"sign in on the dashboard" in data
    assert _raw(site.base, "GET", "/api/export", headers={"Cookie": alice})[0] == 400          # which project?
    with pytest.raises(ClientError, match="agent token"):
        Client(site.base.replace("127.0.0.1", "localhost"), token=token).export()


# ---- a list from before sign-in is brought in as a project, not left behind

def _old_list(path, pepper=None):
    from oneknock.registry import Registry
    old = Registry(path, pepper=pepper)
    old.add_operator("alice")
    old.add_operator("bob")
    old.claim("alice", WHO, "email", label="Asha Rao")
    old.sent("alice", 1)
    old.claim("bob", {"x": "@example_gita"}, "x")
    old.claim("bob", {"email": "stop@example.org"}, "email")
    old.suppress("bob", 3)
    return old


def test_a_list_from_before_sign_in_becomes_a_project_with_its_holds_handed_to_real_people(tmp_path):
    import hashlib
    site = Site(tmp_path, None)
    _old_list(tmp_path / "registry.db")
    before = hashlib.sha256((tmp_path / "registry.db").read_bytes()).hexdigest()

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], capture_output=True, text=True, timeout=30,
                              cwd=tmp_path, env={"PYTHONPATH": SRC, "PATH": ""})
    folder = str(site.acc.folder)
    args = ["project", "adopt", "registry.db", "--accounts", folder, "--owner", ALICE, "--name", "Outreach",
            "--as", "alice=" + ALICE, "--as", "carol=carol@example.org"]
    pre = cli(*args)
    assert pre.returncode == 0 and pre.stdout.startswith("PREVIEW") and "3 people" in pre.stdout
    assert "alice: 1 claimed or contacted, handed to alice@example.org" in pre.stdout
    assert "bob: 1 claimed or contacted, NOT handed to anybody" in pre.stdout and "--as bob=EMAIL" in pre.stdout
    assert "carol: holds nobody in this list" in pre.stdout
    assert site.acc.overview() == [] and list((site.acc.folder / "projects").iterdir()) == []       # nothing was kept
    done = cli(*args, "--as", "bob=" + BOB, "--apply")
    assert done.returncode == 0 and done.stdout.startswith("ADOPTED") and "handed to bob@example.org" in done.stdout
    assert hashlib.sha256((tmp_path / "registry.db").read_bytes()).hexdigest() == before             # the old file is as it was
    [project] = site.acc.overview()
    assert project["name"] == "Outreach" and project["owner"] == ALICE and project["people"] == 3    # alice, bob, carol
    alice, bob = site.sign_in(ALICE), site.sign_in(BOB)
    p = project["id"]
    mine = site.post("/api/people", {"owner": ALICE}, alice, p)[1]["people"]
    assert [(m["label"], m["state"], m["owner"]) for m in mine] == [("Asha Rao", "sent", ALICE)]
    assert site.post("/api/claim", {"identifiers": WHO, "channel": "linkedin"}, bob, p)[1]["outcome"] == "taken"
    assert site.post("/api/claim", {"identifiers": {"email": "stop@example.org"}, "channel": "email"}, alice, p)[1][
        "outcome"] == "do_not_contact"                                                              # "stop" came along
    assert site.post("/api/sent", {"identifiers": {"x": "@example_gita"}}, bob, p)[1]["outcome"] == "recorded"
    assert site.acc.registry({"id": p}).operators() == []                                           # the old tokens are gone
    assert cli("project", "adopt", "registry.db", "--accounts", folder).returncode == 1              # no --owner
    assert cli("project", "adopt", "nothing.db", "--accounts", folder, "--owner", ALICE).returncode == 1
    bad = cli("project", "adopt", "registry.db", "--accounts", folder, "--owner", ALICE, "--as", "alice")
    assert bad.returncode == 1 and "OPERATOR=EMAIL" in bad.stderr
    site.httpd.shutdown()


def test_a_list_made_with_another_pepper_is_not_adopted(tmp_path, clock):
    from oneknock.registry import WrongPepper
    _old_list(tmp_path / "registry.db", pepper="the old pepper")
    acc = Accounts(tmp_path / "data", pepper="a different one", clock=clock)
    with pytest.raises(WrongPepper):
        acc.adopt(tmp_path / "registry.db", ALICE, "Outreach", {"alice": ALICE}, apply=True)
    assert acc.overview() == [] and list((acc.folder / "projects").iterdir()) == []
    with pytest.raises(Invalid, match="can't be read as a OneKnock registry"):
        acc.adopt(acc.folder / "accounts.db", ALICE, apply=True)                # a database, but not a list
    assert list((acc.folder / "projects").iterdir()) == []
    same = Accounts(tmp_path / "data2", pepper="the old pepper", clock=clock)
    out = same.adopt(tmp_path / "registry.db", ALICE, None, {"alice": ALICE}, apply=True)
    assert out["applied"] and out["name"] == "Imported list" and out["people"] == 3
    reg = same.registry(same.project(ALICE, out["id"]))
    assert reg.check(WHO, viewer=BOB)["verdict"] == "taken"


# ---- what a role allows is read when the change is made, not when the request began

def test_a_project_never_ends_up_without_its_owner(site):
    """A hand-over and a removal that crossed left projects nobody could administer: the old owner's "remove" went
    by the role it had read before, and so did the new owner's "leave"."""
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    site.post("/api/members", {"email": BOB}, alice, p)
    acc = site.acc
    before_a, before_b = acc.project(ALICE, p), acc.project(BOB, p)          # as two requests read them, before:
    acc.hand_over(ALICE, before_a, BOB)                                       # ...the project changes hands
    with pytest.raises(Invalid, match="needs its owner"):
        acc.remove_member(ALICE, before_a, BOB)                               # alice still believed she owned it
    with pytest.raises(Invalid, match="needs its owner"):
        acc.remove_member(BOB, before_b, BOB)                                 # bob still believed he was a member
    with pytest.raises(Exception, match="only the project's owner"):
        acc.add_member(ALICE, before_a, EVE)
    with pytest.raises(Exception, match="only the project's owner"):
        acc.delete_project(before_a, before_a["name"], ALICE)
    assert {m["email"]: m["role"] for m in acc.members(before_a)} == {BOB: "owner", ALICE: "member"}
    acc.remove_member(ALICE, acc.project(ALICE, p), ALICE)                    # a member can still leave
    acc.delete_project(acc.project(BOB, p), "Outreach", BOB)
    assert acc.overview() == []


def test_adding_removing_and_adding_again_sends_one_invitation(site, clock):
    alice = site.sign_in(ALICE)
    p = site.project(alice)
    sent = lambda: [m[0] for m in site.mail if "added to a project" in m[1]]       # noqa: E731
    assert site.post("/api/members", {"email": BOB}, alice, p)[1] == {"email": BOB, "added": True}
    for _ in range(3):
        site.post("/api/members/remove", {"email": BOB}, alice, p)
        assert site.post("/api/members", {"email": BOB}, alice, p)[1]["added"] is True
    assert sent() == [BOB]
    clock.forward(25)
    site.post("/api/members/remove", {"email": BOB}, alice, p)
    site.post("/api/members", {"email": BOB}, alice, p)
    assert sent() == [BOB, BOB]


def test_one_mailbox_has_one_allowance_of_codes_however_its_address_is_dressed_up(hosted):
    """Where anybody may sign up, dana@ could be sent five codes an hour, dana+1@ five more, dana+2@ five more:
    hundreds of emails an hour to one person who never asked for any."""
    ask = lambda address: hosted.post("/auth/code", {"email": address})[0]        # noqa: E731
    assert [ask(f"dana+{i}@example.org") for i in range(7)] == [200] * 5 + [429] * 2
    assert ask("dana@example.org") == 429 and ask("dan@example.org") == 200
    assert ask("da.na@example.org") == 200                                         # outside Gmail a dot is another mailbox
    box = "notarealmailboxforoneknocktests"
    gmail = [f"n.o.t.{box[3:]}@gmail.com", f"{box}@googlemail.com", f"{box}+x@gmail.com", f"{box}@gmail.com", f"not.{box[3:]}@gmail.com"]
    assert [ask(a) for a in gmail] == [200] * 5 and ask(f"no.t{box[3:]}@gmail.com") == 429
    # each code still belongs to the address it was asked for, and removing somebody clears what was counted for them
    hosted.acc.add_user("erin+work@example.org")
    cookie = hosted.sign_in("erin+work@example.org")
    assert hosted.get("/api/me", cookie)[1]["operator"] == "erin+work@example.org"
    hosted.acc.remove_user("erin+work@example.org")
    with hosted.acc._tx(write=False) as c:
        assert not c.execute("SELECT 1 FROM attempts WHERE who LIKE 'erin%'").fetchone()


def test_a_stranger_on_one_network_cannot_keep_somebody_from_signing_in_on_a_new_device(site, clock):
    """Five codes an hour for an address were five for everybody together: one person asking once a minute kept its
    owner out of every new device for as long as they went on."""
    def ask(ip):
        return site.post("/auth/code", {"email": ALICE}, cookie="", **{"X-Forwarded-For": ip})[0]
    for _ in range(3):                                      # hour after hour
        assert [ask("203.0.113.66") for _ in range(7)] == [200] * 5 + [429] * 2
        assert ask("198.51.100.5") == 200                   # Alice, from her own network
        clock.forward(1.01)
    # her inbox is still protected: ten an hour, from however many networks
    sent = len(site.mail)
    assert [ask(f"203.0.113.{i}") for i in range(12)] == [200] * 10 + [429] * 2 and len(site.mail) == sent + 10


def test_removing_somebody_while_they_open_a_project_leaves_nothing_of_theirs(tmp_path):
    """The removal went through the projects they had, and one opened a moment later stayed: a list nobody could open
    or delete, or one under the address that was just erased."""
    acc = Accounts(tmp_path / "data")
    acc.add_user(BOB)
    for round_ in range(12):
        acc.add_user(ALICE)
        acc.new_project(ALICE, "First")
        stop, made = threading.Event(), []

        def keep_opening():
            while not stop.is_set():
                try:
                    made.append(acc.new_project(ALICE, f"More {round_}"))
                except Refused as e:
                    if e.code == 401:
                        return
        t = threading.Thread(target=keep_opening)
        t.start()
        acc.remove_user(ALICE)
        stop.set()
        t.join()
        assert acc.projects(ALICE) == [] and acc.overview() == [] and list((tmp_path / "data/projects").glob("*.db")) == []
    with pytest.raises(Refused, match="sign in first"):
        acc.new_project(ALICE, "After")
    assert acc.users() == [BOB]


def test_a_stranger_added_by_mistake_is_not_kept_once_they_are_out(site):
    """An address typed wrongly into "Add" is some stranger's. It stayed on the server for good, and on an
    invitation-only server it stayed allowed to sign in."""
    alice = site.sign_in(ALICE)
    p, q = site.project(alice), site.project(alice, "Second")
    add = lambda who, where: site.post("/api/members", {"email": who}, alice, where)[0]            # noqa: E731
    drop = lambda who, where: site.post("/api/members/remove", {"email": who}, alice, where)[0]    # noqa: E731
    assert add("strnager@example.org", p) == add("strnager@example.org", q) == 200
    assert drop("strnager@example.org", p) == 200 and "strnager@example.org" in site.acc.users()   # still in the other
    assert drop("strnager@example.org", q) == 200 and "strnager@example.org" not in site.acc.users()
    assert site.post("/auth/code", {"email": "strnager@example.org"}, cookie="")[0] == 200 and site.mail[-1][0] == "strnager@example.org"
    assert "added" in site.mail[-1][1]                      # the invitation, and no code after it
    # somebody who has signed in stays, and so does somebody whoever runs the server added
    add(BOB, p)
    site.sign_in(BOB)
    site.acc.add_user("carol@example.org")
    add("carol@example.org", p), add("dave@example.org", p), add("erin@example.org", p)
    site.acc.add_user("erin@example.org")                   # invited first, then added by whoever runs the server
    assert site.post("/api/projects/delete", {"name": "Outreach"}, alice, p)[0] == 200
    assert site.acc.users() == [ALICE, BOB, "carol@example.org", "erin@example.org"]


def test_a_team_can_be_added_in_one_sitting_and_a_free_account_cannot_mail_strangers_in_bulk(hosted):
    """Everybody could add twenty people a day: too few for a large team's first day, and a lot of invitations to
    strangers for an account that cost nothing."""
    alice = hosted.sign_in(ALICE)
    p = hosted.project(alice)

    def add(i):
        status, body, _ = hosted.post("/api/members", {"email": f"mate{i}@example.org"}, alice, p)
        if status == 200 and hosted.acc.plan(ALICE) == "free":
            hosted.post("/api/members/remove", {"email": f"mate{i}@example.org"}, alice, p)
        return status, body
    assert [add(i)[0] for i in range(5)] == [200] * 5
    status, body = add(5)
    assert status == 429 and "5 people a day" in body["error"]
    hosted.acc.set_plan(ALICE, "team")
    assert [add(i)[0] for i in range(10, 34)] == [200] * 24 and add(99)[0] == 403          # 25 with Alice: all it holds


def test_a_database_from_before_invitations_were_marked_still_opens(tmp_path, clock):
    acc = Accounts(tmp_path / "data", clock=clock)
    acc.add_user(ALICE)
    with acc._tx() as c:
        c.execute("ALTER TABLE users DROP COLUMN invited")
    again = Accounts(tmp_path / "data", clock=clock)
    p = again.new_project(ALICE, "Outreach")
    again.add_member(ALICE, p, BOB)
    assert again.users() == [ALICE, BOB]
    again.remove_member(ALICE, p, BOB)
    assert again.users() == [ALICE]                         # and those who were there before are kept as they were
