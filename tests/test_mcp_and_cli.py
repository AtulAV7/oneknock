"""The Claude-facing tools and the command line, each run as a real subprocess against a real local server."""
import json
import os
import subprocess
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")
FX = Path(__file__).parent / "fixtures"


def _env(base, operator):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ONEKNOCK_")}
    return {**env, "PYTHONPATH": SRC, "ONEKNOCK_URL": base, "ONEKNOCK_OPERATOR": operator}


def _mcp(base, operator, *messages):
    """Start the stdio MCP server as Claude would, send JSON-RPC lines, return the replies."""
    p = subprocess.run([sys.executable, "-m", "oneknock.mcp_server"], env=_env(base, operator), text=True,
                       input="".join(json.dumps(m) + "\n" for m in messages), capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return [json.loads(ln) for ln in p.stdout.splitlines()]


def _call(i, tool, **args):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": tool, "arguments": args}}


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}}
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def test_handshake_and_tool_list(served):
    base, _ = served
    init, tools = _mcp(base, "alice", INIT, READY, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert init["result"]["serverInfo"]["name"] == "oneknock" and "tools" in init["result"]["capabilities"]
    assert "contact nobody" in init["result"]["instructions"]
    names = [t["name"] for t in tools["result"]["tools"]]
    assert names == ["oneknock_check", "oneknock_claim", "oneknock_sent", "oneknock_release", "oneknock_reply",
                     "oneknock_stop", "oneknock_list"]
    assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools["result"]["tools"])


def test_two_claude_sessions_share_one_registry(served):
    """Two separate MCP server processes (two laptops' Claude sessions), one registry server."""
    base, reg = served
    a = _mcp(base, "alice", INIT, READY,
             _call(2, "oneknock_claim", email="asha.rao@example.org", linkedin="in/asha-rao-example", channel="email",
                   label="Asha Rao"))[1]["result"]
    assert a["isError"] is False and a["structuredContent"]["outcome"] == "granted"
    assert a["content"][0]["text"].startswith("Granted")
    pid = a["structuredContent"]["person"]["person_id"]

    b = _mcp(base, "bob", INIT, READY,
             _call(2, "oneknock_check", linkedin="https://www.linkedin.com/in/asha-rao-example/"),
             _call(3, "oneknock_claim", linkedin="https://www.linkedin.com/in/asha-rao-example/", channel="linkedin"),
             _call(4, "oneknock_sent", person_id=pid),
             _call(5, "oneknock_claim", name="Asha Rao", org="Example Health", channel="x"))
    assert b[1]["result"]["structuredContent"]["verdict"] == "taken"
    assert b[2]["result"]["structuredContent"]["outcome"] == "taken"
    assert b[2]["result"]["content"][0]["text"].startswith("TAKEN")
    assert b[3]["result"]["structuredContent"]["outcome"] == "not_yours"
    assert b[4]["result"]["structuredContent"]["outcome"] == "granted"      # a name alone proves nothing

    done = _mcp(base, "alice", INIT, READY, _call(2, "oneknock_sent", person_id=pid, note="batch-01"),
                _call(3, "oneknock_list", mine=True, state="sent"))
    assert done[1]["result"]["structuredContent"]["outcome"] == "recorded"
    assert [p["label"] for p in done[2]["result"]["structuredContent"]["people"]] == ["Asha Rao"]
    assert reg.stats()["states"] == {"claimed": 1, "sent": 1, "do_not_contact": 0, "free": 0, "expired": 0}


def test_possible_match_tells_claude_to_ask_the_user(served):
    base, _ = served
    _mcp(base, "alice", INIT, READY, _call(2, "oneknock_claim", name="Asha Rao", org="Example Health",
                                          channel="linkedin"))
    r = _mcp(base, "bob", INIT, READY,
             _call(2, "oneknock_claim", email="asha.rao@example.org", name="Asha Rao", org="Example Health",
                   channel="email"))[1]["result"]
    assert r["structuredContent"]["outcome"] == "possible_match" and r["structuredContent"]["person"] is None
    assert "ask whether it is the same person" in r["content"][0]["text"]


def test_errors_are_reported_not_raised(served):
    base, _ = served
    r = _mcp(base, "alice", INIT, _call(2, "oneknock_claim", channel="email"), _call(3, "no_such_tool"),
             {"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
    assert r[1]["result"]["isError"] is True and "identifier" in r[1]["result"]["content"][0]["text"]
    assert r[2]["error"]["code"] == -32602 and r[3]["error"]["code"] == -32601
    down = _mcp("http://127.0.0.1:9", "alice", INIT, _call(2, "oneknock_claim", x="@example_asha", channel="x"))
    assert down[1]["result"]["isError"] is True and "don't contact anyone" in down[1]["result"]["content"][0]["text"]


def _cli(base, operator, *args):
    return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], env=_env(base, operator), text=True,
                          capture_output=True, timeout=60)


def test_cli_claim_sent_and_exit_codes(served):
    base, _ = served
    a = _cli(base, "alice", "claim", "--email", "asha.rao@example.org", "--channel", "email", "--label", "Asha Rao")
    assert a.returncode == 0 and a.stdout.startswith("GRANTED")
    b = _cli(base, "bob", "claim", "--email", "Asha.Rao@example.org", "--channel", "linkedin")
    assert b.returncode == 2 and b.stdout.startswith("TAKEN") and "by alice on email" in b.stdout
    assert _cli(base, "alice", "sent", "--email", "asha.rao@example.org").stdout.startswith("RECORDED")
    assert "1 contacted" in _cli(base, "alice", "stats").stdout
    assert "Asha Rao" in _cli(base, "bob", "list", "--state", "sent").stdout
    assert _cli("http://127.0.0.1:9", "alice", "check", "--x", "@a").returncode == 1


def test_cli_import_previews_then_applies(served):
    base, reg = served
    f = str(FX / "history_email.csv")
    pre = _cli(base, "alice", "import", f, "--channel", "email", "--owner", "alice")
    assert pre.returncode == 0 and pre.stdout.startswith("PREVIEW") and "imported" in pre.stdout
    assert reg.stats()["people"] == 0
    assert _cli(base, "alice", "import", f, "--channel", "email", "--owner", "alice", "--apply").stdout.startswith("APPLIED")
    li = _cli(base, "bob", "import", str(FX / "history_linkedin.csv"), "--channel", "linkedin",
              "--owner", "bob")
    assert "REVIEW" in li.stdout and "by alice on email" in li.stdout
    assert reg.stats()["states"]["sent"] == 3


def test_a_second_session_of_the_same_operator_is_told_not_to_send_again(served):
    base, _ = served
    ids = {"email": "asha.rao@example.org"}
    first = _mcp(base, "alice", INIT, READY, _call(2, "oneknock_claim", channel="email", **ids),
                 _call(3, "oneknock_claim", channel="email", **ids), _call(4, "oneknock_sent", **ids))
    assert "another of your sessions" in first[2]["result"]["content"][0]["text"]      # held, not yet sent
    r = _mcp(base, "alice", INIT, READY, _call(2, "oneknock_claim", channel="linkedin", **ids))[1]["result"]
    assert r["structuredContent"]["outcome"] == "already_contacted"
    assert r["content"][0]["text"].startswith("ALREADY CONTACTED")
    assert _cli(base, "alice", "claim", "--email", ids["email"], "--channel", "email").returncode == 2


def test_only_protocol_versions_we_speak_are_agreed_to(served):
    base, _ = served
    future = {**INIT, "params": {**INIT["params"], "protocolVersion": "2099-01-01"}}
    assert _mcp(base, "alice", future)[0]["result"]["protocolVersion"] != "2099-01-01"
    assert _mcp(base, "alice", INIT)[0]["result"]["protocolVersion"] == "2025-06-18"


def test_tools_say_which_ones_only_read_and_which_cannot_be_undone(served):
    base, _ = served
    tools = _mcp(base, "alice", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[0]["result"]["tools"]
    hints = {t["name"]: t["annotations"] for t in tools}
    assert {n for n, h in hints.items() if h["readOnlyHint"]} == {"oneknock_check", "oneknock_list"}
    assert {n for n, h in hints.items() if h["destructiveHint"]} == {"oneknock_stop"}


def test_a_script_that_runs_twice_is_not_told_to_go_ahead_twice(served):
    """Scripts send on exit status 0. A run that stopped between its claim and its sent must not get 0 again."""
    base, _ = served
    who = ("--email", "ben.okoro@example.org")
    first = _cli(base, "alice", "claim", *who, "--channel", "email")
    again = _cli(base, "alice", "claim", *who, "--channel", "email")
    assert first.returncode == 0 and again.returncode == 3
    assert again.stdout.startswith("ALREADY YOURS") and "check before sending again" in again.stdout
    assert _cli(base, "alice", "check", *who).returncode == 3
    assert _cli(base, "alice", "sent", *who).returncode == 0
    assert _cli(base, "alice", "claim", *who, "--channel", "email").returncode == 2        # already contacted
    assert _cli(base, "alice", "check", "--email", "nobody.yet@example.org").returncode == 0


def test_the_tools_refuse_what_they_cannot_read_and_keep_running(served):
    """`different_person: "false"` was read as true; an argument under an unknown name was dropped; five odd
    messages ended the stdio server."""
    base, reg = served
    name = {"name": "Asha Rao", "org": "Example Health"}
    out = _mcp(base, "alice", INIT, READY,
               _call(2, "oneknock_claim", channel="email", email="asha.rao@example.org", **name),
               {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": ["2025-06-18"]},
               {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": "oneknock_claim"},
               {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": ["x"], "arguments": {}}},
               {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "oneknock_sent", "arguments": [1]}},
               {"jsonrpc": "2.0", "id": 7, "result": {"ok": True}},
               {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": [1]},
               {"jsonrpc": "2.0", "id": 8, "method": "ping"})
    by_id = {r["id"]: r for r in out}
    assert by_id[2]["result"]["structuredContent"]["outcome"] == "granted"
    assert all(by_id[i]["error"]["code"] == -32602 for i in (3, 4, 5, 6)) and 7 not in by_id
    assert by_id[8]["result"] == {}                                           # still answering after all of that
    bob = _mcp(base, "bob", INIT, READY,
               _call(2, "oneknock_claim", channel="email", email="a.rao@example.org", **name),
               _call(3, "oneknock_claim", channel="email", email="a.rao@example.org", different_person="false", **name),
               _call(4, "oneknock_claim", channel="email", Email="a.rao@example.org", linkedin="in/a-rao-77"),
               _call(5, "oneknock_stop", person_id=True),
               _call(6, "oneknock_list", state="contacted"))
    by_id = {r["id"]: r["result"] for r in bob}
    assert by_id[2]["structuredContent"]["outcome"] == "possible_match"
    for i, word in ((3, "true or false"), (4, "'Email'"), (5, "record number"), (6, "state must be")):
        assert by_id[i]["isError"] is True and word in by_id[i]["content"][0]["text"], i
        assert "contact nobody" in by_id[i]["content"][0]["text"]
    assert reg.stats()["people"] == 1 and reg.people()[0]["state"] == "claimed"


def test_the_tools_say_so_when_a_claim_uncovers_a_teammate_cleared_for_the_same_person(served):
    base, _ = served
    _mcp(base, "alice", INIT, READY, _call(2, "oneknock_claim", channel="email", email="asha.rao@example.org"))
    _mcp(base, "bob", INIT, READY, _call(2, "oneknock_claim", channel="x", x="@example_asha"))
    both = _mcp(base, "alice", INIT, READY, _call(2, "oneknock_claim", channel="email", email="asha.rao@example.org",
                                                  x="@example_asha"))[1]["result"]
    assert both["structuredContent"]["double_hold"][0]["lost"] == "bob"
    assert "Tell the user before sending anything" in both["content"][0]["text"]


# ---- the command line in a script, and in a terminal

def test_a_mistyped_command_is_an_error_and_never_reads_as_do_not_contact(served):
    base, _ = served
    for args in (["claim", "--email", "a@example.org"],                       # no --channel
                 ["claim", "--email", "a@example.org", "--channel", "fax"],
                 ["clam", "--email", "a@example.org"], ["sent"], ["release"], [], ["list", "--limit", "many"]):
        p = _cli(base, "alice", *args)
        assert p.returncode == 1 and "usage:" in p.stderr and p.stdout == "", args


def test_a_label_cannot_take_over_the_terminal_and_an_odd_locale_cannot_turn_yes_into_an_error(served):
    base, reg = served
    reg.claim("bob", {"email": "esc@example.org"}, "email", label="plain")
    with reg._tx() as c:                    # as an older version, or a file edited by hand, could have left it
        c.execute("UPDATE persons SET label = ?", ("Asha\x1b[2J\x1b[31m Rao\u202e\x07",))
    shown = _cli(base, "alice", "list").stdout
    assert "\x1b" not in shown and "\x07" not in shown and "\u202e" not in shown and "Asha?[2J?[31m Rao??" in shown
    assert "\x1b" not in _cli(base, "alice", "check", "--email", "esc@example.org").stdout
    env = {**_env(base, "alice"), "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0",
           "PYTHONIOENCODING": "ascii"}
    p = subprocess.run([sys.executable, "-m", "oneknock.cli", "claim", "--email", "zofia@example.org", "--channel",
                        "email", "--label", "Zofia \u0141ukasiewicz \u00b7 \u0906\u0936\u093e"],
                       env=env, capture_output=True, timeout=60)
    assert p.returncode == 0 and p.stdout.startswith(b"GRANTED") and b"Zofia ?ukasiewicz" in p.stdout, p.stderr


def test_the_client_goes_nowhere_but_the_registry(served, monkeypatch):
    """A redirect was followed with the token attached, a proxy from the environment was asked for 127.0.0.1, and
    any JSON with an "outcome" in it was believed."""
    import http.server
    import threading
    from oneknock.client import Client, ClientError
    import pytest
    base, _ = served
    seen = []

    class Other(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body, code = b'{"outcome": "granted", "person": {"person_id": 1}}', 404
            if self.path.startswith("/redirect"):
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/stolen")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path.startswith("/page"):
                body, code = b"<html>Welcome to the hotel wifi</html>", 200
            if self.path.startswith("/list"):
                body, code = b'["granted"]', 200
            if self.path.startswith("/text"):
                body, code = b'{"outcome": "granted", "person": "Asha Rao"}', 200
            if self.path.startswith("/odd"):
                body, code = b'{"outcome": "granted", "person": null, "matches": ["Asha"]}', 200
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST

        def log_message(self, *a):
            pass
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    there = f"http://127.0.0.1:{other.server_address[1]}"
    try:
        who = {"email": "a@example.org"}
        with pytest.raises(ClientError, match="redirect"):
            Client(there + "/redirect", token="ok_secret").claim(who, "email")
        assert [p for p, _ in seen] == ["/redirect/api/claim"]              # it never went on to /stolen
        # a 404 with "granted" in it, a web page, a list, and an answer whose person or matches are only words
        for path in ("", "/page", "/list", "/text", "/odd"):
            with pytest.raises(ClientError, match="not a OneKnock registry"):
                Client(there + path, operator="alice").claim(who, "email")
        # a proxy named in the environment is not asked about this machine
        monkeypatch.setenv("http_proxy", there)
        monkeypatch.setenv("HTTP_PROXY", there)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("NO_PROXY", raising=False)
        before = len(seen)
        assert Client(base, operator="alice").claim(who, "email")["outcome"] == "granted"
        assert len(seen) == before
    finally:
        other.shutdown()
        other.server_close()
    # what is wrong with the settings is said without repeating a secret
    for bad in ("ok_abc def", "ok_abc\nX-Injected: 1", "ok_\u0141"):
        with pytest.raises(ClientError) as e:
            Client(base, token=bad)
        assert "ONEKNOCK_TOKEN" in str(e.value) and "abc" not in str(e.value)
    assert Client(base, token="  ok_abc\n").token == "ok_abc"
    with pytest.raises(ClientError, match="ONEKNOCK_OPERATOR"):
        Client(base, operator="\u0141ukasz")
    import oneknock.client
    import oneknock.server
    assert oneknock.client.REFUSALS == oneknock.server.REFUSALS
    for pasted in (base + "/app", base + "/mcp", base + "/", " " + base + " "):
        assert Client(pasted, operator="alice").me()["operator"] == "alice"
    with pytest.raises(ClientError, match="ONEKNOCK_OPERATOR"):
        Client(base).me()


def test_a_wrong_token_is_explained_in_the_words_of_the_command_line(tmp_path):
    import threading
    from oneknock.client import Client, ClientError
    from oneknock.registry import Registry
    from oneknock.server import make_server
    import pytest
    reg = Registry(tmp_path / "t.db")
    token = reg.add_operator("alice")
    httpd = make_server(reg, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with pytest.raises(ClientError, match="ONEKNOCK_TOKEN was refused"):
            Client(base, token="ok_wrong").me()
        with pytest.raises(ClientError, match="needs a token: set ONEKNOCK_TOKEN"):
            Client(base, operator="alice").me()
        assert Client(base, token=token).people(state="sent", q="nobody") == []
        from oneknock.accounts import Accounts
        acc = Accounts(tmp_path / "data")
        signin = make_server(None, "127.0.0.1", 0, accounts=acc)
        threading.Thread(target=signin.serve_forever, daemon=True).start()
        there = f"http://127.0.0.1:{signin.server_address[1]}"
        for kw in ({}, {"operator": "alice"}):              # what somebody coming from the one-machine trial has set
            with pytest.raises(ClientError, match="People and agents, create a token, and set ONEKNOCK_TOKEN"):
                Client(there, **kw).me()
        signin.shutdown(), signin.server_close()
        with pytest.raises(ClientError, match="state must be one of"):
            Client(base, token=token).people(state="contacted")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_upkeep_commands_say_no_when_there_is_nothing_to_do(tmp_path):
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], capture_output=True, text=True, timeout=30,
                              cwd=tmp_path, env={"PYTHONPATH": SRC, "PATH": ""})
    assert cli("operator", "add", "alice").returncode == 0
    gone = cli("operator", "remove", "nobody")
    assert gone.returncode == 1 and "no operator named nobody" in gone.stderr
    assert cli("operator", "remove", "alice").returncode == 0 and cli("operator", "list").stdout.startswith("(none")
    for days in ("-1", "nan", "inf"):
        bad = cli("scrub", "--days", days)
        assert bad.returncode == 1 and "--days must be 0 or more" in bad.stderr, days
    assert cli("scrub", "--days", "0").returncode == 0


def test_the_client_still_lists_from_a_server_that_only_knows_the_older_request(monkeypatch):
    """The command line may be newer than the server it talks to."""
    import http.server
    import threading
    from oneknock.client import Client
    asked = []

    class Older(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._say(404, b'{"error": "not found"}')

        def do_GET(self):
            asked.append(self.path)
            self._say(200, b'{"people": [{"person_id": 7}]}')

        def _say(self, code, body):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    older = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Older)
    threading.Thread(target=older.serve_forever, daemon=True).start()
    try:
        c = Client(f"http://127.0.0.1:{older.server_address[1]}", operator="alice")
        assert c.people(state="sent", q="asha rao") == [{"person_id": 7}]
        assert asked == ["/api/people?state=sent&q=asha+rao"]
    finally:
        older.shutdown()
        older.server_close()


# ---- upkeep on the server's machine, run by hand

def _run(*args, cwd, **env):
    return subprocess.run([sys.executable, "-m", "oneknock.cli", *args], capture_output=True, text=True, timeout=30,
                          cwd=cwd, env={"PYTHONPATH": SRC, "PATH": "", **env})


def test_an_upkeep_command_run_without_the_servers_settings_does_not_lock_the_server_out(tmp_path):
    """The install steps add the first person before the service has ever started, from a shell that doesn't have
    the pepper. That recorded "this folder has no pepper", and the service, which has one, then refused to start."""
    from oneknock.accounts import Accounts
    from oneknock.registry import Registry, WrongPepper
    import pytest
    folder = tmp_path / "data"
    assert _run("user", "add", "you@example.org", "--accounts", str(folder), cwd=tmp_path).returncode == 0
    server = Accounts(folder, pepper="the real pepper")              # the service starts, and records its pepper
    assert server.users() == ["you@example.org"]
    by_hand = _run("user", "list", "--accounts", str(folder), cwd=tmp_path)             # now it is checked
    assert by_hand.returncode == 1 and "different ONEKNOCK_PEPPER" in by_hand.stderr and "--env-file" in by_hand.stderr
    env = tmp_path / "oneknock.env"
    env.write_text('# settings\nONEKNOCK_BIND=127.0.0.1\nONEKNOCK_PEPPER="the real pepper"\n; a comment\n'
                   "ONEKNOCK_MAIL_FROM=OneKnock <login@example.org>\nPATH=/nowhere\n\nnot a setting\n")
    ok = _run("--env-file", str(env), "user", "list", "--accounts", str(folder), cwd=tmp_path)
    assert ok.returncode == 0 and ok.stdout.strip() == "you@example.org"
    assert _run("--env-file", str(tmp_path / "missing.env"), "user", "list", "--accounts", str(folder), cwd=tmp_path).returncode == 1
    # the same for a registry kept under operator tokens: adding an operator records no pepper either
    assert _run("operator", "add", "alice", "--db", "reg.db", cwd=tmp_path).returncode == 0
    Registry(tmp_path / "reg.db", pepper="the real pepper").claim("alice", {"email": "a@example.org"}, "email")
    assert _run("operator", "list", "--db", "reg.db", cwd=tmp_path).stdout.strip() == "alice"
    with pytest.raises(WrongPepper):
        Registry(tmp_path / "reg.db", pepper="another")


def test_the_server_says_where_its_registry_is_and_when_it_made_a_new_one(tmp_path):
    """Started from another folder, it made an empty ./oneknock.db there and said only "db: oneknock.db"."""
    import time

    def first_line(*args):
        p = subprocess.Popen([sys.executable, "-m", "oneknock.cli", "serve", "--port", "0", *args], cwd=tmp_path,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PYTHONPATH": SRC, "PATH": ""})
        try:
            return p.stdout.readline()
        finally:
            p.terminate()
            p.wait(10)
    where = str(tmp_path / "oneknock.db").replace("/private", "")       # macOS puts its temporary folders under /private
    new = first_line()
    assert f"db: {where}" in new.replace("/private", "") and "NEW, empty registry" in new
    again = first_line()
    assert "NEW" not in again and where in again.replace("/private", "")
    time.sleep(0.2)
    for args, words in ((["--port", "99999"], "--port must be between"), (["--db", "no/such/folder/x.db"], "can't open or make")):
        bad = _run("serve", *args, cwd=tmp_path)
        assert bad.returncode == 1 and words in bad.stderr and "Traceback" not in bad.stderr, bad.stderr


def test_a_long_import_that_stops_part_way_says_what_is_already_in(tmp_path, monkeypatch, capsys):
    import http.server
    import threading
    from oneknock import cli
    calls = []

    class Flaky(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            rows = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["rows"]
            calls.append(len(rows))
            ok = len(calls) < 3
            body = json.dumps({"applied": True, "summary": {"imported": len(rows)},
                               "rows": [{"row": i + 1, "outcome": "imported"} for i in range(len(rows))]}
                              if ok else {"error": "internal error"}).encode()
            self.send_response(200 if ok else 500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    flaky = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=flaky.serve_forever, daemon=True).start()
    f = tmp_path / "long.csv"
    f.write_text("email\n" + "".join(f"p{i}@example.org\n" for i in range(7)))
    monkeypatch.setattr(cli, "CHUNK", 2)
    monkeypatch.setenv("ONEKNOCK_URL", f"http://127.0.0.1:{flaky.server_address[1]}")
    monkeypatch.setenv("ONEKNOCK_OPERATOR", "alice")
    monkeypatch.delenv("ONEKNOCK_TOKEN", raising=False)
    try:
        assert cli.main(["import", str(f), "--channel", "email", "--apply"]) == 1
        said = capsys.readouterr().err
        assert "The first 4 rows of the file (to line 5) were imported" in said and "again is safe" in said
    finally:
        flaky.shutdown()
        flaky.server_close()


def test_the_stdio_tools_answer_a_list_of_messages_on_one_line(served):
    base, _ = served
    p = subprocess.run([sys.executable, "-m", "oneknock.mcp_server"], env=_env(base, "alice"), text=True,
                       input=json.dumps([INIT, READY, {"jsonrpc": "2.0", "id": 2, "method": "ping"}, 7]) + "\n",
                       capture_output=True, timeout=60)
    assert p.returncode == 0
    [answers] = [json.loads(ln) for ln in p.stdout.splitlines()]
    assert [a.get("id") for a in answers] == [1, 2, None] and answers[2]["error"]["code"] == -32600


def test_the_command_line_takes_an_import_back(served, tmp_path):
    base, reg = served
    f = tmp_path / "sent.csv"
    f.write_text("Email,Status\nasha.rao@example.org,sent\nben.okoro@example.org,sent\n")
    assert "No import of yours" in _cli(base, "alice", "undo-import").stdout
    bare = _cli(base, "alice", "import", str(f), "--apply")         # said once, not as "invalid" on every row
    assert bare.returncode == 1 and bare.stderr.count("--channel email") == 1 and reg.stats()["people"] == 0
    done = _cli(base, "alice", "import", str(f), "--channel", "email", "--apply")
    assert done.returncode == 0 and "oneknock undo-import 1" in done.stdout
    assert "undo-import" not in _cli(base, "alice", "import", str(f), "--channel", "email").stdout      # a preview
    listed = _cli(base, "alice", "undo-import")
    assert listed.returncode == 0 and "import 1: 2 row(s); can be taken back for another 59 minute(s)" in listed.stdout
    other = _cli(base, "bob", "undo-import", "1")
    assert other.returncode == 1 and "made by somebody else" in other.stdout and reg.stats()["people"] == 2
    back = _cli(base, "alice", "undo-import", "1")
    assert back.returncode == 0 and "taken back. 2 people are as they were before it" in back.stdout
    assert reg.stats()["people"] == 0
    again = _cli(base, "alice", "undo-import", "1", "9")
    assert again.returncode == 1 and "only once" in again.stdout and "no import with that number" in again.stdout
    assert _cli(base, "alice", "undo-import", "one").returncode == 1
