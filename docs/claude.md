# Using OneKnock from Claude

`oneknock.mcp_server` is a stdio MCP server. It holds no data: each tool call goes to the registry server named in
`ONEKNOCK_URL`, as the operator whose token is in `ONEKNOCK_TOKEN`. Two Claude sessions on two laptops pointed at
the same URL are therefore granted or refused by the same registry.

## Tools

| Tool | Does |
|---|---|
| `oneknock_check` | Read-only: is this person free, taken, or a possible match? |
| `oneknock_claim` | Reserve before contacting. Outcomes: `granted`, `already_yours`, `taken`, `possible_match`, `do_not_contact` |
| `oneknock_sent` | Record that the message went out (holder only) |
| `oneknock_release` | Give up an unused claim |
| `oneknock_stop` | The person said stop: do not contact, for everyone |
| `oneknock_list` | People in the registry, with labels and masked hints |

## Set up, per laptop (not done yet)

1. Clone this repository.
2. Copy `.mcp.json.example` to `.mcp.json` in the project where the outreach session runs, and set `PYTHONPATH` to
   this repository's `src` and `ONEKNOCK_URL` to the shared server. `.mcp.json` is git-ignored here.
3. Put your own token in your shell environment as `ONEKNOCK_TOKEN`; the example reads it from there, so no token
   is written into a file in a repository.
4. Start Claude Code in that project and approve the `oneknock` server when asked.

For a single-machine trial, leave the token out, run `oneknock serve`, and set `ONEKNOCK_URL` to
`http://127.0.0.1:8787` and `ONEKNOCK_OPERATOR` to your name.

## The rule to give Claude

Add to the outreach project's `CLAUDE.md`/`AGENTS.md`:

```
Before contacting anyone on email, LinkedIn or X, call oneknock_claim with every identifier you have for them.
Contact them only if the outcome is granted or already_yours. Right after the message is out, call oneknock_sent.
On taken or do_not_contact, skip the person. On possible_match, stop and show me the matches; never decide
same_as or different_person yourself. If OneKnock can't be reached, contact nobody and tell me.
```

## What is and isn't verified

- Verified: the server speaks MCP's JSON-RPC over stdio (initialize, tools/list, tools/call), and two separate
  server processes acting as two operators coordinate through one registry (`tests/test_mcp_and_cli.py`).
- Not verified: registration inside a real Claude Code session. Nothing has been added to any Claude
  configuration.
- A tool description is an instruction, not an enforcement. OneKnock cannot stop a session that sends without
  asking. For scripted sending, call `oneknock claim` in the script and send only on exit status 0.
