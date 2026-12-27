# Using OneKnock from Claude and other agents

The registry server speaks MCP itself, at `/mcp` (Streamable HTTP). An agent needs the URL and an operator token:
nothing to clone or install. Two sessions on two laptops pointed at the same URL are granted or refused by the same
registry, and the token decides which operator each one is.

## Tools

| Tool | Does |
|---|---|
| `oneknock_check` | Read-only: is this person free, taken, or a possible match? |
| `oneknock_claim` | Reserve before contacting. Outcomes: `granted`, `already_yours`, `already_contacted`, `taken`, `possible_match`, `do_not_contact` |
| `oneknock_sent` | Record that the message went out (holder only) |
| `oneknock_release` | Give up an unused claim |
| `oneknock_reply` | Record what came of a message: `replied`, `signed_up`, or `none` to undo |
| `oneknock_stop` | The person said stop: do not contact, for everyone |
| `oneknock_list` | People in the registry, with labels and masked hints, a page at a time |

When it connects, the agent is told which project its token works in. A claim that uncovers a double hold (two people
had each been told yes before the registry learned they meant one person) says so, and tells the agent to stop and
tell you.

## Set up, per laptop

1. On the dashboard open **People and agents** and create a token. It shows the whole command for Claude Code: run it
   in your own terminal and you are done. A token is one person in one project, and can only do outreach.

   To keep the token out of Claude Code's settings file, put it in your shell environment as `ONEKNOCK_TOKEN` and use
   step 2.
2. Add the server to Claude Code, for every project:

   ```
   claude mcp add --scope user --transport http oneknock https://your-registry.example/mcp \
     --header 'Authorization: Bearer ${ONEKNOCK_TOKEN}'
   ```

   Or copy `.mcp.json.example` to `.mcp.json` in one project. Keep the single quotes: Claude Code fills in the
   variable when it connects.
3. `claude mcp list` should show `oneknock` as connected.

Any other MCP client that supports Streamable HTTP and a custom header works the same way. Clients that only accept
OAuth sign-in don't: the server has no OAuth.

**Clients that only speak stdio, or a single-machine trial.** Run `python3 -m oneknock.mcp_server` with `PYTHONPATH`
set to this repository's `src`, `ONEKNOCK_URL`, and `ONEKNOCK_TOKEN` (or `ONEKNOCK_OPERATOR` for a local open server).

**Several agents for one person.** Sessions that share a token are one operator. A second session is told when the
person was already messaged, and warned when a claim is held but unsent. To have the registry refuse it outright, give
that agent its own sign-in address (or, on a server without email sign-in, its own operator).

## The rule to give Claude

Add to the outreach project's `CLAUDE.md`/`AGENTS.md`:

```
Before contacting anyone on email, LinkedIn or X, call oneknock_claim with every identifier you have for them.
Contact them only if the outcome is granted, or already_yours and you made that claim in this session. Right after
the message is out, call oneknock_sent. On taken, already_contacted or do_not_contact, skip the person. On
possible_match, stop and show me the matches; never decide same_as or different_person yourself. If OneKnock can't be reached, contact nobody and tell me.
```

## What it can't do

- A tool description is an instruction, not an enforcement. OneKnock cannot stop a session that sends without
  asking. For scripted sending, call `oneknock claim` in the script and send only on exit status 0. Status 3 means
  you already held the person with no message recorded, which is where a script that stopped between its claim and
  its `sent` finds itself when it runs again: it must not send without checking.
