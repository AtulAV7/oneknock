<p align="center"><img src="src/oneknock/web/logo.svg" width="96" alt="OneKnock logo"></p>

# OneKnock

**One person, one knock.** A shared registry that helps a team and its AI agents avoid contacting the same person
twice across email, LinkedIn and X.

When two people (or two Claude sessions) run outreach from separate laptops, each keeps its own list. The same
founder gets an email from one of you on Monday and a LinkedIn note from the other on Tuesday. OneKnock is the one
place everybody asks first:

1. **Claim** the person before you contact them. Of any number of simultaneous claims, exactly one is granted.
2. Contact them only if the claim was **granted**.
3. Record **sent**. From then on they show as taken to everyone, on every channel.

It is a small server with a dashboard, a command line and tools for Claude. Standard-library Python and SQLite,
nothing to install.

> **Status: a shared server has been running since 2026-12-26**, on the version before email sign-in. Two operators' tokens were tested against it from one
> laptop with an invented person. It holds no real contacts yet, and use from two laptops hasn't been verified. What
> remains is in [docs/shared-deployment.md](docs/shared-deployment.md).

## What it does and doesn't promise

OneKnock prevents a duplicate only when all of these hold:

- **everyone claims before contacting.** It cannot stop an operator or an agent that sends without asking;
- **the identities are linked.** It knows an email address and a LinkedIn profile are one person only if some
  claim or import gave it both, or an operator said so;
- **ambiguous matches get reviewed.** A look-alike comes back as a question, and a person has to answer it.

Within those conditions the claim itself is exact: it is decided inside one database write lock on one server, not
by two people reading a spreadsheet at the same moment.

Other things worth knowing:

- **Built for agents.** Claude gets `oneknock_claim`, `oneknock_sent` and friends as tools, with the rule written
  into the tool descriptions: no grant, no message. That is an instruction to the agent, not an enforcement.
- **Holds no contact list.** The registry stores fingerprints of addresses and handles, not the addresses.
- **Doesn't guess identity.** It does not decide that two records are one person from a name.

## Try it (one machine)

```bash
git clone <this repo> && cd oneknock
export PYTHONPATH=src
python3 -m oneknock.cli serve            # http://127.0.0.1:8787, open mode, this machine only
```

In another terminal:

```bash
export PYTHONPATH=src ONEKNOCK_OPERATOR=alice
python3 -m oneknock.cli claim --email asha.rao@example.org --channel email --label "Asha Rao"
python3 -m oneknock.cli sent  --email asha.rao@example.org
ONEKNOCK_OPERATOR=bob python3 -m oneknock.cli claim --email Asha.Rao@example.org --channel linkedin   # TAKEN
```

Open <http://127.0.0.1:8787> for the dashboard. Run the tests with `python3 -m pytest -q` (needs pytest).

### With sign-in and projects

```bash
python3 -m oneknock.cli user add you@example.org --accounts data      # the first person
python3 -m oneknock.cli serve --accounts data                         # sign-in codes are printed in this terminal
```

People sign in with a code sent to their email, create projects and add each other by email. Each project is a separate
list. Agents get their own token under **People and agents**. To send real emails, see
[docs/shared-deployment.md](docs/shared-deployment.md).

## The pieces

| | |
|---|---|
| `src/oneknock/identity.py` | Turns an email, LinkedIn profile, X handle or name+organisation into a comparable key |
| `src/oneknock/registry.py` | The rules and the SQLite store: claim, sent, release, do-not-contact, import |
| `src/oneknock/accounts.py`, `mail.py` | Email sign-in, projects, who is in them, agent tokens |
| `src/oneknock/server.py` | The HTTP API and the dashboard. The only thing that touches the database |
| `src/oneknock/client.py`, `cli.py` | The command line, a client of the server |
| `src/oneknock/mcp_server.py` | Tools for Claude and other agents: served at `/mcp`, or run over stdio |
| `src/oneknock/importer.py` | Reads a CSV of past outreach for a preview-first import |
| `src/oneknock/web/` | The dashboard and the logo |
| `deploy/` | systemd units, a Caddy route and the daily backup for the one shared server |
| `docs/` | [design](docs/design.md), [Claude setup](docs/claude.md), [shared deployment](docs/shared-deployment.md) |

## How identity works

| You give | Matching |
|---|---|
| Email | Exact, ignoring letter case. For `gmail.com`/`googlemail.com` only, dots and `+tags` are ignored, because Google documents that. On other domains `a.rao@`, `arao@` and `a.rao+news@` are three addresses; a `+tag` variant is flagged for review |
| LinkedIn | The profile name after `/in/`, ignoring case and URL decoration |
| X | The handle, ignoring case, `@` and URL decoration |
| Name + organisation | Proves nothing by itself. If a look-alike is already held, the claim returns **possible match** and reserves nothing until a person says "same person" or "different person" |

Records are linked only by an identifier in common or by an operator saying so. Give every identifier you have
with each claim: that is what lets a later claim on another channel find the same person.

## Bringing in past outreach

```bash
python3 -m oneknock.cli import history.csv --channel email --owner alice            # preview, writes nothing
python3 -m oneknock.cli import history.csv --channel email --owner alice --apply
```

Importing the same file twice changes nothing. A person somebody else already contacted is reported as a conflict
and left alone. Ambiguous identities are listed for review; nothing is merged. Column names are in
`src/oneknock/importer.py`. Only synthetic files have been imported so far.

## Limits

- **Not yet verified from two laptops.** Separate laptops each running their own server are separate
  registries and coordinate nothing.
- If two operators know one person by unrelated identifiers, both get a grant. When a later claim links them, the
  registry merges the records, keeps the earlier hold and reports a "double hold" after the fact.
- One server process, one SQLite file. Sized for a small team.
- Labels and hints are free text typed by operators and may identify people. `oneknock scrub --days N` erases them.
- The server speaks plain HTTP and must sit behind TLS to be shared. It refuses to listen beyond localhost
  otherwise.
- The Claude tools have been used by real Claude Code sessions from one laptop only ([docs/claude.md](docs/claude.md)).
- No license file yet: all rights reserved until the owner chooses one.
