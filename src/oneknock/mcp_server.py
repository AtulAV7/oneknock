"""OneKnock as tools for Claude (or any MCP client), standard library only.

The tools are reached two ways, with the same definitions and answers:

- over HTTP, at /mcp on the registry server (server.py). Nothing to install: a URL and an operator token;
- over stdio, by running this module. It holds no data: every call goes to the server at ONEKNOCK_URL.

Setup is in docs/claude.md, with the rule: claim before contacting, contact only if granted, record sent afterwards.
"""
from __future__ import annotations

import json
import sys

from . import __version__
from .client import Client, ClientError
from .identity import CHANNELS, REPLIES

_IDS = {
    "email": {"type": "string", "description": "Email address"},
    "linkedin": {"type": "string", "description": "LinkedIn profile URL, or the part after /in/"},
    "x": {"type": "string", "description": "X (Twitter) handle or profile URL"},
    "name": {"type": "string", "description": "Full name. Only used together with org, and only ever to flag a "
                                              "possible match for a person to review"},
    "org": {"type": "string", "description": "Organisation the person works at"},
}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")     # newest first

_WHO = {"person_id": {"type": "integer", "description": "The record number from a claim or check"}, **_IDS}

TOOLS = [
    {"name": "oneknock_check",
     "description": "Read-only: has anyone on the team claimed or contacted this person, on any channel? Give "
                    "every identifier you have. Reserves nothing: before actually contacting someone you must "
                    "call oneknock_claim, because another operator can claim them between a check and a send.",
     "inputSchema": {"type": "object", "properties": _IDS}},
    {"name": "oneknock_claim",
     "description": "Reserve a person BEFORE contacting them. Atomic across the whole team. Contact the person "
                    "only if the outcome is 'granted', or 'already_yours' and this session made that claim. On "
                    "'taken', 'already_contacted' or 'do_not_contact', do not contact them. On 'possible_match' nothing was reserved: show the matches to the user and let "
                    "them decide; never set same_as or different_person on your own judgment.",
     "inputSchema": {"type": "object", "required": ["channel"], "properties": {
         **_IDS,
         "channel": {"type": "string", "enum": list(CHANNELS), "description": "Where you are about to contact them"},
         "label": {"type": "string", "description": "Optional text for the dashboard, e.g. the person's name"},
         "same_as": {"type": "integer", "description": "Only when the user confirmed a possible match IS this "
                                                        "record number"},
         "different_person": {"type": "boolean", "description": "Only when the user confirmed a possible match "
                                                                "is somebody else"}}}},
    {"name": "oneknock_sent",
     "description": "Record that the message actually went out. Only works for a person you hold; call it right "
                    "after sending. An unused claim expires (72 hours by default) and frees the person.",
     "inputSchema": {"type": "object", "properties": {
         **_WHO, "channel": {"type": "string", "enum": list(CHANNELS)},
         "note": {"type": "string", "description": "Optional, e.g. the batch name"}}}},
    {"name": "oneknock_release",
     "description": "Give up a claim you are not going to use, so a teammate can contact the person instead.",
     "inputSchema": {"type": "object", "properties": _WHO}},
    {"name": "oneknock_reply",
     "description": "Record what came of a message somebody on the team sent: 'replied', 'signed_up', or 'none' to "
                    "undo. Use it when you have seen the reply or the sign-up, not on a guess. For 'don't contact "
                    "me', use oneknock_stop instead.",
     "inputSchema": {"type": "object", "required": ["reply"], "properties": {
         **_WHO, "reply": {"type": "string", "enum": list(REPLIES)}}}},
    {"name": "oneknock_stop",
     "description": "The person asked not to be contacted. Blocks everyone on every channel, permanently. Use "
                    "only when the user tells you the person said stop.",
     "inputSchema": {"type": "object", "properties": _WHO}},
    {"name": "oneknock_list",
     "description": "List people in the registry: yours or everyone's, by state. Shows labels and masked hints, "
                    "never full addresses (the registry does not keep them).",
     "inputSchema": {"type": "object", "properties": {
         "state": {"type": "string", "enum": ["claimed", "sent", "do_not_contact", "free", "expired"]},
         "reply": {"type": "string", "enum": list(REPLIES), "description": "Only people already contacted, by what "
                                                                            "came of it; none means no reply yet"},
         "mine": {"type": "boolean"}, "q": {"type": "string", "description": "Search labels, or an exact address, "
                                                                             "profile link or @handle"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "How many to return, 200 if left out"},
         "offset": {"type": "integer", "minimum": 0, "description": "How many to skip, to read on when total is "
                                                                    "larger than what you got"}}}},
]


_READ_ONLY = {"oneknock_check", "oneknock_list"}
for _t in TOOLS:
    _t["annotations"] = {"readOnlyHint": _t["name"] in _READ_ONLY, "destructiveHint": _t["name"] == "oneknock_stop",
                         "openWorldHint": False}


def _ids(args: dict) -> dict:
    return {k: args.get(k) or "" for k in _IDS}


def call_tool(client: Client, name: str, args: dict) -> dict:
    known = _ARGS.get(name)
    if known is None:
        raise KeyError(name)
    unknown = [str(k)[:40] for k in args if k not in known]
    if unknown:         # "Email" or "twitter" used to be dropped, and the person claimed without it
        raise ValueError(f"unknown argument {', '.join(map(repr, unknown))}; this tool takes {', '.join(sorted(known))}")
    ids = _ids(args)
    some = ids if any(ids.values()) else None
    if name == "oneknock_check":
        return client.check(ids)
    if name == "oneknock_claim":
        return client.claim(ids, args.get("channel"), args.get("label"), args.get("different_person") or False,
                            None, args.get("same_as"))
    if name == "oneknock_sent":
        return client.sent(args.get("person_id"), some, args.get("channel"), args.get("note"))
    if name == "oneknock_release":
        return client.release(args.get("person_id"), some)
    if name == "oneknock_reply":
        return client.reply(args.get("reply") or "", args.get("person_id"), some)
    if name == "oneknock_stop":
        return client.suppress(args.get("person_id"), some)
    if name == "oneknock_list":
        owner = client.me()["operator"] if args.get("mine") else None
        return client.page(state=args.get("state"), owner=owner, q=args.get("q"), reply=args.get("reply"),
                           limit=args.get("limit"), offset=args.get("offset"))
    raise KeyError(name)


_ARGS = {t["name"]: set(t["inputSchema"]["properties"]) for t in TOOLS}

_DOUBLE = ("NOTE: before the registry knew these identifiers were one person, a teammate had also been cleared to "
           "contact them (see double_hold). Tell the user before sending anything.")
_LAPSED = ("NOTE: a teammate held this person before you and let the claim run out without recording a message "
           "(see lapsed). The registry can't know that none went. Tell the user, so they can ask that teammate first.")

_ADVICE = {
    "granted": "Granted: you may contact this person now. Call oneknock_sent as soon as the message is out.",
    "already_yours": "You already hold this person and no message is recorded. If this session made that claim, go "
                     "ahead and call oneknock_sent when the message is out. If it didn't, another of your sessions "
                     "may be about to message them: ask the user first.",
    "already_contacted": "ALREADY CONTACTED: this operator has already messaged this person. Do not send a first "
                         "message again. Only if the user asks for a follow-up: send it, then call oneknock_sent.",
    "taken": "TAKEN: a teammate holds or has contacted this person. Do not contact them.",
    "possible_match": "POSSIBLE MATCH: nothing was reserved. Do not contact them. Show the matches to the user "
                      "and ask whether it is the same person.",
    "do_not_contact": "DO NOT CONTACT: this person asked not to be contacted.",
    "not_contacted": "Nobody has recorded a message to this person, so there is no reply to record.",
    "not_yours": "You don't hold this person, so nothing was recorded. Claim first.",
}


def handle(client_factory, msg: dict, about: str = "") -> dict | None:
    mid, method = msg.get("id"), msg.get("method")
    if mid is None or (method is None and ("result" in msg or "error" in msg)):
        return None                       # a notification, or an answer to something: nothing to say back

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def bad(message):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": message}}

    params = msg.get("params")
    if params is not None and not isinstance(params, dict):
        return bad("params must be an object")
    if method == "initialize":
        asked = (params or {}).get("protocolVersion")
        return ok({"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": "oneknock", "version": __version__},
                   "instructions": "One person, one knock. Before contacting anyone on email, LinkedIn or X, call "
                                   "oneknock_claim and contact them only if it is granted. Afterwards call "
                                   "oneknock_sent. If the registry can't be reached, contact nobody." + about})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        p = params or {}
        args = p.get("arguments") or {}
        if not isinstance(args, dict):
            return bad("arguments must be an object")
        if not isinstance(p.get("name"), str) or p["name"] not in _ARGS:
            return bad("unknown tool")
        try:
            out = call_tool(client_factory(), p["name"], args)
            if not isinstance(out, dict):
                raise ClientError("the registry gave an answer that isn't one")
        except (ClientError, ValueError) as e:
            return ok({"content": [{"type": "text", "text": f"OneKnock error: {e}. Nothing was claimed or recorded, "
                                                            "so contact nobody on the strength of this call."}],
                       "isError": True})
        except Exception as e:   # noqa: BLE001  whatever went wrong, the agent must hear "no", not silence
            sys.stderr.write(f"oneknock: tool {p['name']}: {type(e).__name__}: {e}\n")
            return ok({"content": [{"type": "text", "text": "OneKnock error: something went wrong inside the "
                                                            "registry. Contact nobody on the strength of this call."}],
                       "isError": True})
        word = out.get("outcome") or out.get("verdict") or ""
        text = "\n".join(x for x in (_ADVICE.get(word, "") if isinstance(word, str) else "",
                                      _DOUBLE if out.get("double_hold") else "",
                                      _LAPSED if out.get("lapsed") else "", json.dumps(out, indent=2)) if x)
        return ok({"content": [{"type": "text", "text": text}], "structuredContent": out,
                   "isError": False})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            def one(m):
                if not isinstance(m, dict):
                    return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "not a request"}}
                try:
                    return handle(Client, m)
                except Exception as e:   # noqa: BLE001  one odd message must not end the session
                    sys.stderr.write(f"oneknock: {type(e).__name__}: {e}\n")
                    return {"jsonrpc": "2.0", "id": m.get("id"), "error": {"code": -32603, "message": "internal error"}}
            if isinstance(msg, list):       # several messages on one line: each is answered, in one list
                reply = [r for r in map(one, msg[:50]) if r is not None] or None
            else:
                reply = one(msg) if isinstance(msg, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
