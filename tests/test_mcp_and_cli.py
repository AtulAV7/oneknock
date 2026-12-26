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
    assert names == ["oneknock_check", "oneknock_claim", "oneknock_sent", "oneknock_release", "oneknock_stop",
                     "oneknock_list"]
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
    assert reg.stats()["states"] == {"claimed": 1, "sent": 1, "do_not_contact": 0, "free": 0}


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
