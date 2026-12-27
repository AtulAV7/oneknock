# Design

## The problem

Outreach is run by more than one operator, each with a Claude session, each on their own laptop, across email,
LinkedIn and X. Lists kept per laptop and per channel cannot stop two people contacting the same person.

## One source of truth

```
 laptop A                                   laptop B
 ┌──────────────┐                           ┌──────────────┐
 │ Claude ─ MCP │──┐                     ┌──│ Claude ─ MCP │
 │ CLI          │──┤   HTTPS + token     ├──│ CLI          │
 │ browser      │──┘         │           └──│ browser      │
 └──────────────┘            ▼              └──────────────┘
                    ┌──────────────────┐
                    │ OneKnock server  │  one process
                    │  SQLite file     │  one database
                    └──────────────────┘
```

Every client is thin. Nothing but the server opens the database, so there is exactly one place where a claim is
decided. A laptop that cannot reach the server gets an error that says to contact nobody; there is no offline mode,
on purpose, because an offline claim is a guess.

## The rule

One person, one knock. A person is *held* by an operator from the moment a claim is granted. A hold is either

- `claimed`: reserved, not yet contacted. Expires after 72 hours (configurable per claim) so a forgotten
  reservation doesn't block the person forever. The holder can still record a send after expiry if nobody else
  has taken the person.
- `sent`: contacted. Never expires. The holder's own next claim answers `already_contacted`, a refusal, because
  several sessions can share one operator. A follow-up needs no new claim: it is recorded with `sent`.

Three corrections exist, each for the person who made the mistake and nobody else.

- A `sent` recorded by mistake can be taken back for fifteen minutes (`unsend`): the person is a claim again, so
  nobody else is let in. It takes back one thing: a follow-up if one was recorded since, else the message. After
  that a message stays for good.
- A claim that ran out can be taken up again by its record number (`renew`), because the list shows no address to
  type a second time. Anybody else's record is claimed by its identifiers, so the look-alike check runs; `renew`
  runs it too when the claim had lapsed.
- An import can be taken back as a whole for an hour (`undo_import`). While it can be, the registry keeps what each
  row wrote: the hold it replaced, the message it recorded, the identifiers it added. Taking it back puts each
  person back exactly as they were, and somebody the import added who is known by nothing else leaves the list (the
  record number is retired, never given out again). A person is left untouched, and counted, when something has
  happened to them since: a follow-up, a stop, a join with another record, or a later import that names them too.
  "Stop" is never taken back or narrowed: opt-outs the file carried stay, and so does every identifier the import
  added to somebody on do-not-contact, because a stop given since may rest on one of them.

What came of a message is kept beside the hold: no reply, `replied` or `signed_up`. Anybody on the team may record it.
It blocks and frees nobody. It goes when the message is taken back or the person says stop, and taking an import back
puts it back as it was; whoever has had one recorded since is left alone.

While a person is held, every other operator's claim is refused on every channel. `sent` is only accepted from the
holder, so there is no way to record a message without having claimed first. `do not contact` blocks everyone
permanently and erases the person's label and hints.

## Why claims are atomic

- Every write runs in `BEGIN IMMEDIATE`, which takes SQLite's single write lock before reading. Two claims for the
  same person run one after the other; the second sees the first.
- `holds.person_id` is a primary key and strong fingerprints are unique, so even a logic bug could not store two
  holders for one person.
- Tested with 40 threads, 8 separate processes, 24 HTTP clients and 12 CLI processes racing for one person:
  one grant each time (`tests/test_concurrency.py`, `tests/test_server.py`).

What the lock cannot do: stop an operator who never asks, and know that two unrelated identifiers are one person.

## Identity

The registry stores `SHA-256(kind:normalised value)` (HMAC-SHA-256 if `ONEKNOCK_PEPPER` is set on the server) and
a masked hint such as `a•••@example.org`. Not the identifier.

Strong identifiers (email, LinkedIn profile, X handle) match exactly after only the rewriting the provider itself
guarantees; see `identity.py`. Weak keys (name + organisation, and an email with its `+tag` removed on a
non-Google domain) never match. They produce `possible_match`, which reserves nothing and waits for a person:

- `same_as=<record>`: it is that person. The identifiers are attached to that record.
- `override_weak`: it is somebody else. A new record is made and the pair is remembered as distinct, so the
  question isn't asked again.

The one case where a name is enough: a request with nothing but name + organisation meeting a record with nothing
but the same name + organisation, held by the asker or by nobody. There is no second identifier on either side to
disagree, so it is the same record.

Two strong identifiers given together in one claim are an operator's statement that they belong to one person. If
they were on two records, the records merge, the earlier hold stands, and a `double_hold` event is logged if both
had live holders. An import never merges; it reports `review` instead.

## Email sign-in and projects

A server started with `--accounts DIR` adds people and projects around the registry (`accounts.py`):

- **Sign-in** is an eight-digit code sent by email: ten minutes, one use, five tries. One mailbox gets
  five codes an hour asked for from one network and ten in all; `+tags`, and dots at Gmail, count as the same mailbox.
  A code belongs to the browser that asked for it (a ten-minute cookie marks it), so somebody who only knows an
  address can neither use up the tries of a code its owner is waiting for nor replace it. A visitor gets 30 wrong
  codes an hour. A browser that has signed in keeps a mark for that address (a keyed hash, for about a year) and
  with it an allowance of codes of its own, which a stranger asking for the same address can't use up. A code
  printed on the server with `oneknock user code` has twelve digits, works in any browser, and is not used up by
  wrong guesses.
  The session is an HttpOnly, SameSite=Strict cookie for 30 days. Codes, sessions and tokens are stored as hashes.
- **Who may sign in**: by default only an address somebody added. The answer to "send me a code" is the same either way,
  so it doesn't reveal who has an account.
- **A project is a registry in its own SQLite file.** The rules and the locking are unchanged, and no query can reach
  across projects. A claim's owner is the person's email address.
- **Roles**: the owner adds and removes people, can release a teammate's unused claim, and can make somebody in the
  project its owner. Members do outreach and can leave. A project you aren't in answers the same as one that doesn't
  exist. Removing somebody ends their tokens for that project at once, and any request of theirs still on its way is
  refused: who is asking is settled when a request's body has arrived, not when it began. What they claimed stays.
- **Agent tokens** belong to one person in one project. They do outreach and read the list. They can't add people,
  see who is in the project, open projects, make tokens or download the list.

Deleting a project removes its database file; the owner types its name to confirm. `oneknock user remove EMAIL` says
what it would erase (the person, and the projects they own with their lists) and does it only with `--yes`. What the
person claimed in other people's projects stays held, under "former member" instead of their address.

**The hosted service** (`ONEKNOCK_HOSTED=1`) adds the public site at `/`, moves the dashboard to `/app`, and limits what
an account may have to one project of three people. That is free, and it is all that is offered. Whoever runs the
service can give one account more room by hand (`oneknock user plan EMAIL team`: twenty projects of twenty-five people).
A server you run yourself has neither limit.

**Limits that keep one visitor from spoiling it for the rest**: sign-in codes are capped per address, per network and, for
new addresses, for the whole server; an identifier longer than 500 characters is ignored; a name shared by more than 50
records is refused rather than compared; a hosted project stops growing at 100 MB; a request has a time to have
arrived by, and so has the reading of its answer; headers are capped at 32 KiB; at most 512 connections are open, 64
requests in hand for one visitor, and two imports worked on at once. With less than 200 MB free on the disk, whatever
grows without end is refused (claims, imports, follow-ups, new projects) and says why. "Do not contact" is always
recorded, and so is `sent` on a claim already made: those two are what the rule rests on, and there are only as many
of them as there are claims.

Not built: taking payments, renaming a project, a list of signed-in devices.

## Without email sign-in: operators and tokens

- **Open mode** (no operators registered): loopback only; the operator name comes from a header. For trying it out.
- **Token mode**: `oneknock operator add NAME` prints a token once and stores its SHA-256. Every API call needs
  `Authorization: Bearer`. The token decides who you are; a name header is ignored.

A server other machines will reach is started with `--shared` (implied when listening beyond loopback). A shared
server never uses open mode: it won't start without operators and answers 503 if they are all removed. In token
mode an import row can only be owned by the operator whose token sent it. Open mode refuses requests that carry
proxy headers.

The server refuses to bind beyond loopback without operators and `--behind-tls`. The client refuses to send a token
over plain `http://` to another machine. In loopback mode the server rejects foreign `Host` and `Origin` headers.

## How the pages are drawn

No build step and nothing from anywhere else: plain JavaScript, plain CSS and one font file, all served by the same
server under a policy that allows nothing inline and no other site.

- `door.js` draws doors with WebGL2. The shape of a door is worked out once, into pictures of its depth, its surfaces and
  how much light reaches each part. After that a frame only has to light them, so a wall of a hundred doors costs about
  what one does. It stops drawing when nothing moves, when the tab is hidden and when the doors are out of sight. It draws
  as sharply as the screen shows, up to a 4K picture, and while things move on a machine that can't keep up it draws a
  smaller one. It also makes the sound of the knocker, from noise and a few tones: there is no recording.
- `scene.js` is the evening street behind the dashboard. It decides nothing. It watches what `app.js` writes on the page
  and has the doors show the same, so an answer reads the same with the picture and without it.
- `home.js` is the public front page. Its numbers are counted from a small simulation as it runs, in the browser, and it
  asks the server for nothing but where the public code is.
- `base.css` has the paints, the brass and the typeface. `doorstep.woff2` is OneKnock's own typeface, drawn by
  `design/doorstep.py`.

Where there is no WebGL2, or `door.js` didn't arrive, the doors are painted with CSS, and everything works. For somebody
who has asked their system for less motion, lights change and nothing swings. Every answer is written in words as well as
shown in light.

Look at a change in Safari as well as in Chrome, because every iPhone uses Safari's engine and it differs in three ways
that matter here:

- It allows a sound only if the page asks during a press, a tap or a key, so `door.js` gets the sound ready then, not when
  the ring lands.
- It squares off a `clip-path` whose corners are rounder than fit, even by a fraction of a pixel.
- An iPhone zooms in on a field whose text is smaller than 16 pixels.

## Data kept

A list (one file without sign-in, one file per project with it):

| Table | Holds |
|---|---|
| `persons` | id, optional label, do-not-contact flag |
| `aliases` | fingerprint, kind, masked hint |
| `holds` | owner, channel, state, times |
| `touches` | each recorded send, with its optional note |
| `events` | who did what to which record, and when: claims, sends, releases, merges, imports |
| `imports`, `import_log` | each import (who, when, how many rows); for an hour, what each row wrote, so it can be taken back |
| `operators` | name, token hash (without sign-in only) |

With sign-in, `accounts.db` beside the projects:

| Table | Holds |
|---|---|
| `users` | email address, when they were added or first signed in, plan. Somebody who was added to a project and never signed in is erased once they are in none |
| `projects`, `members` | each project's name, who is in it and who owns it |
| `sessions`, `tokens` | hashes of sign-in sessions and agent tokens, never the secrets |
| `pending` | hashes of sign-in codes not yet used, for ten minutes |
| `attempts` | sign-in attempts by address and by network, for a day, to enforce the limits |

The list can be taken out as a CSV file (`GET /api/export`, the dashboard, `oneknock export`). It holds what the list
holds: labels, masked hints and who did what, not addresses.

Labels and hints are the only human-readable personal data. `oneknock scrub --days N` erases them for old records
while keeping fingerprints, so the block keeps working. Fingerprints of personal identifiers are still personal
data in most privacy laws; how long to keep them is a decision for the team, not something this code settles.

## Not built

- OAuth for the `/mcp` endpoint. It takes an operator token in a header, which Claude Code and most agent clients
  can send; clients that only sign in with OAuth can't use it.
- Multiple server replicas, or a Postgres backend.
- Undo for a merge, an admin role, per-operator permissions on import.
- Automatic retention schedule.
