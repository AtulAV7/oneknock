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

- If port 8787 is taken, start with `serve --port 8788` and set `ONEKNOCK_URL=http://127.0.0.1:8788` for the commands.
- These docs write `oneknock …` for short. Without installing anything that is `python3 -m oneknock.cli …` with
  `PYTHONPATH=src`; `pip install -e .` gives you the `oneknock` command itself.
- In a script, go by the exit status: `0` go ahead, `2` don't contact, `3` you already hold them and no message is
  recorded (find out whether one went before sending again), `1` something is wrong.

### With sign-in and projects

```bash
python3 -m oneknock.cli user add you@example.org --accounts data      # the first person
python3 -m oneknock.cli serve --accounts data                         # sign-in codes are printed in this terminal
```

People sign in with a code sent to their email, create projects and add each other by email. Each project is a separate
list. Agents get their own token under **People and agents**. To send real emails, see
[docs/shared-deployment.md](docs/shared-deployment.md).

## On the dashboard

Everybody in the list has a door, and the form you ask with is on yours. A granted claim opens it. If they are taken, it
stays shut and the light over it turns red.

- **Claim** or **Just check** a person, with everything you know about them.
- In the list: **Mark sent**, **Release**, and **Said stop** for somebody who asked not to be contacted.
  **Undo sent** shows for fifteen minutes after a Mark sent, for the wrong row; after that a recorded message stays.
  A claim of yours that ran out can be taken up again with **Claim again**.
- Say what came of a message: **No reply**, **Replied** or **Signed up**. Anybody in the project can. The counts above
  the list show each, and picking one shows only those people. The list comes 25 people at a time.
- **Import a CSV** of past outreach, with a preview before anything is saved. For an hour afterwards the same
  dialog lists the import with **Take back**, for the wrong file or a file that was read the wrong way.
- **Download the whole list as a CSV**, **Recent activity** and the sound of the knocker (off until you turn it on) are
  under the list.
- A project's owner adds and removes people, can release a teammate's unused claim, and can make somebody else the
  owner.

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
| `src/oneknock/web/` | The dashboard, the public site and the logo. [How they are drawn](docs/design.md#how-the-pages-are-drawn) |
| `design/` | The source of OneKnock's typeface. Only for changing the letters |
| `deploy/` | systemd units, a Caddy route and the daily backup for a shared server |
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
python3 -m oneknock.cli import history.csv --channel email            # preview, writes nothing
python3 -m oneknock.cli import history.csv --channel email --apply
```

Or use **Import a CSV** on the dashboard. Either way you see what would happen first.

- Rows are imported as you. On a single machine without sign-in, `--owner NAME` imports somebody else's history.
- The file needs a line naming its columns: `email`, `linkedin` or `x`, and optionally name, company, status, date and reply
  (`none`, `replied` or `signed_up`).
  Common names from other tools are recognised (`Email Address`, `LinkedIn Profile`, `Date Sent`, `Stage`), and so is
  LinkedIn's own export of your connections, notes at the top included. The full list is at the top of
  `src/oneknock/importer.py`.
- Only rows that say a message went out are imported. Each row is judged by its own cells: a status ("sent",
  "replied"), a yes or a tick, or a date under a column such as `Date Sent`. "Queued", "draft", "no" and an empty
  cell are left out, and "unsubscribed" becomes do not contact. A file with no such column at all is taken to be a
  list of people you contacted. If your file has its own word for sent, name it: `--sent-status "Stage 3"`.
- The preview says which column was read as what and which were not read, counts the rows under each status with
  how it was read, and lists every row it left out with the reason. Read it before you apply: a column of addresses
  under a name the importer doesn't know shows up there as not read.
- Importing the same file twice changes nothing. A person somebody else already contacted is reported as a conflict
  and left alone. Ambiguous identities are listed for review; nothing is merged.
- An import can be taken back for an hour by whoever made it: `oneknock undo-import` lists yours, and
  `oneknock undo-import 12` takes that one back. Everybody it recorded goes back to how they were before it. Whoever
  has had something recorded since (a follow-up, a stop, a link with another record, a later import that names them
  too) stays as they are, and the answer says how many. "Stop" is never taken back: opt-outs the file carried stay,
  and so does anything it added to somebody who is on do not contact.
- `oneknock export --out list.csv` writes the list back out: labels, masked hints and who did what, never addresses,
  because the registry doesn't keep them. On a server with sign-in the command line works with an agent's token,
  which can't take the whole list: use **Download the whole list as a CSV** on the dashboard there.

## Limits

- Everyone must use the same server. Laptops that each run their own are separate registries and coordinate nothing.
- If two operators know one person by unrelated identifiers, both get a grant. When a later claim links them, the
  registry merges the records, keeps the earlier hold and reports a "double hold" after the fact.
- One server process. One SQLite file, or one per project with sign-in. Sized for a small team: it takes up to 512
  connections at a time and two imports at once.
- Sessions that share one person's token are one operator to the registry. A second session is told "already yours"
  or "already contacted"; it is not refused the way a teammate is.
- Labels and hints are free text typed by operators and may identify people. `oneknock scrub --days N` erases them.
- With less than 200 MB free on the server's disk, new claims, imports, follow-ups and projects are refused with that
  reason. "Stop", and "sent" on a claim already made, are still recorded.
- The server speaks plain HTTP and must sit behind TLS to be shared. It refuses to listen beyond localhost
  otherwise.
