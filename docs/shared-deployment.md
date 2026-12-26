# Shared deployment

How to run one OneKnock server for a team.

## What the shared setup needs

1. **One always-on host** running one `oneknock serve --shared` process with one database file on a persistent disk.
2. **TLS in front.** The server speaks plain HTTP and refuses to listen beyond localhost unless started with
   `--behind-tls`.
3. **A way to send email**, for sign-in codes and invitations.
4. **Each laptop** pointing its CLI, browser and Claude tools at the same HTTPS URL with its own token.
5. **Backups** of the database file, and a decision on retention (`oneknock scrub`).

## Recommended path

OneKnock needs exactly **one** instance. If the team already runs a VM with a TLS reverse proxy (Caddy, nginx),
put it there, on a host that is not one of several load-balanced replicas: two servers would be two registries.
Otherwise a single small VM is enough.

| Step | Who | Needs |
|---|---|---|
| Pick the host: the existing single VM, or a new small one | Owner | A decision. A new burstable VM is a small monthly cost; check your cloud provider's price list before committing. Reusing the existing VM adds none |
| DNS: an `A` record for a subdomain (for example `knock.<your domain>`) to that VM | Whoever manages DNS | Access to the DNS panel |
| Copy this repository to the VM and run the server under systemd or Docker, bound to `127.0.0.1` | Whoever has SSH to the VM | SSH access |
| Add a reverse-proxy route with TLS for the subdomain to `127.0.0.1:8787` | Same | The VM's proxy config |
| Choose an email provider and add the first person on the VM | Same | SMTP settings; `oneknock user add` once |
| Optional: set `ONEKNOCK_PEPPER` so fingerprints are keyed | Same | A random value kept only on the VM |
| Add the database file to an off-VM backup | Same | Backup storage access |
| Each person: sign in, create an agent token, connect Claude ([claude.md](claude.md)) | Each person | Their email |
| Verify from both laptops: claim the same test person at once; exactly one is granted | Both | Five minutes together |
| Import history: preview on each laptop, resolve the review rows, then apply | Each operator | Their own CSV of past outreach |

## Installing it

The files are in `deploy/`: `oneknock.service` (the server, as its own locked-down user), `oneknock-backup.service` and
`.timer` (a daily checked copy of every database, kept 14 days), and `oneknock.caddy` (the TLS route). Put the settings
in `/etc/oneknock.env`, readable by root only:

| Setting | What it is |
|---|---|
| `ONEKNOCK_BIND` | `127.0.0.1` when the proxy is on the same machine, or the VM's private address when it isn't |
| `ONEKNOCK_PEPPER` | A long random value (`openssl rand -hex 32`), set before the first start: a new server won't start without it. Keep a copy off the VM. Never change it, and never add one to a server that already has lists: every fingerprint is keyed by it, so with another one nobody in those lists would match. The server refuses to open a list with a different pepper than it was made with |
| `ONEKNOCK_PUBLIC_URL` | The `https://` address people use. It goes into the emails |
| `ONEKNOCK_SMTP_URL` | `smtps://user:password@host:465` or `smtp://user:password@host:587`, percent-encoded. Any provider |
| `ONEKNOCK_MAIL_FROM` | `OneKnock <login@example.com>`, an address that provider lets you send from |
| `ONEKNOCK_SIGNUP` | `invite` (the default: only people somebody added) or `open` (any address) |
| `ONEKNOCK_SIGNUPS_PER_HOUR` | with `open`: how many addresses that are new here get a code in an hour (300). The log says when it is reached |
| `ONEKNOCK_HOSTED` | `1` only for the public service: shows its site, terms and plans. Leave it out, or `0`, everywhere else |
| `ONEKNOCK_CHECKOUT_URL`, `ONEKNOCK_REPO_URL` | Hosted only: the payment link and the public code. Until they are set, the page asks people to write in and doesn't mention the code |

On an Ubuntu VM, as root, with this repository's `src/` and `deploy/` copied to `/opt/oneknock`:

```
useradd --system --shell /usr/sbin/nologin oneknock
install -d -o oneknock -g oneknock -m 700 /var/lib/oneknock
alias oneknock='PYTHONPATH=/opt/oneknock/src python3 -m oneknock.cli --env-file /etc/oneknock.env'
oneknock user add you@example.com --accounts /var/lib/oneknock
cp /opt/oneknock/deploy/oneknock*.{service,timer} /etc/systemd/system/ && systemctl daemon-reload
systemctl enable --now oneknock.service oneknock-backup.timer
```

- Run the upkeep commands (`user`, `project`, `scrub`) as root with `--env-file /etc/oneknock.env`, as the alias above
  does. They then have the server's settings, the pepper above all, and carry on as the owner of the data folder, so
  the files they make are the server's own. Run without the settings, a command is refused once the server has
  started, because its pepper would not be the server's.
- At the top of the main Caddyfile, cut slow senders off before they reach the server:
  `{ servers { timeouts { read_header 10s` / `read_body 2m } } }`. The server has deadlines of its own as well.
- The first person signs in, creates a project and adds the others on the dashboard.
- The proxy must pass the original `Host` header and add the visitor's address to `X-Forwarded-For`. Caddy does both.
- Serve it under one host name, and redirect any other to it (`www.` to the bare name, say). The sign-in cookie
  belongs to one host, and a sign-in code works only in the browser, on the host, where it was asked for.
- For off-machine backups put `BACKUP_SAS_URL=` (a write-only Azure container URL) in `/etc/oneknock-backup.env`.
  The script deletes local archives after 14 days. It can't delete what it uploaded, because its URL only lets it
  write: set a lifecycle rule on the container that deletes blobs older than 14 days, or copies of deleted projects
  stay there for good.

## Upgrading a server that is already running

Copy the new `src/` and `deploy/` over the old, keep `/etc/oneknock.env` exactly as it is, and restart. Nothing in the
data folder needs converting: each database brings itself up to date when it is opened.

- **Change no setting in the same step, the pepper least of all.** The first start with this version records in each
  database which pepper it was made with (none counts too). From then on a wrong or missing pepper is refused. On that
  first start there is nothing recorded yet to refuse it with: a pepper added or changed at that moment is accepted,
  and every list already there stops matching.
- A server that has run without a pepper keeps running without one, and says so in its log.
- A list kept under operator tokens is not opened by a server started with `--accounts`; see "Moving from operator
  tokens to sign-in" below.

## Looking after it

All of these run on the server's machine, as root, with the server's settings: `oneknock` here is the alias from
the install steps, `PYTHONPATH=/opt/oneknock/src python3 -m oneknock.cli --env-file /etc/oneknock.env`.

| Command | Does |
|---|---|
| `oneknock user add EMAIL --accounts DIR` | Lets an address sign in. `user list` shows who can |
| `oneknock user code EMAIL --accounts DIR` | Prints a sign-in code, for when an email doesn't arrive or somebody else has used up the address's codes for the hour. Twelve digits, good in any browser, once, for ten minutes |
| `oneknock user remove EMAIL --accounts DIR` | Says what it would erase: the person and the projects they own. Add `--yes` to do it |
| `oneknock project list --accounts DIR` | Every project: its id, how many people are in it, its owner and name |
| `oneknock project owner ID EMAIL --accounts DIR` | Gives a project to an address, when its owner can no longer sign in. The old owner stays in it as a member |
| `oneknock scrub --days N --accounts DIR` | Erases labels and hints of people first seen more than N days ago, in every project. Fingerprints stay, so nobody becomes free |

The server's log (`journalctl -u oneknock`) says when an email could not be sent and when the hourly limit on new
sign-ups was reached. `GET /api/health` shows `"mail": "failing"` for fifteen minutes after a failed email, and the
sign-in page tells people so.

**Keep an eye on the disk.** With less than 200 MB free, the server refuses new claims, imports, follow-ups and
projects, and tells whoever asked that the disk is nearly full (HTTP 507). "Stop", and "sent" on a claim already
made, are still recorded, and people can still sign in. Old backups are the usual cause: `deploy/backup.sh` keeps
fourteen days of them in the same folder.

**Somebody imported the wrong file.** For an hour they can take it back themselves: **Take back** in the import
dialog, or `oneknock undo-import` on their own machine. After the hour it stays; there is no command that does it
for them.

## Restoring a backup

An archive holds `accounts.db` and `projects/*.db`, each a complete, checked copy.

```
systemctl stop oneknock
mv /var/lib/oneknock /var/lib/oneknock.before-restore
install -d -o oneknock -g oneknock -m 700 /var/lib/oneknock
sudo -u oneknock tar -xzf /var/lib/oneknock.before-restore/backups/oneknock-YYYY-MM-DD.tar.gz -C /var/lib/oneknock
systemctl start oneknock
```

- Restore into an empty folder, as above. Next to a live database SQLite keeps two more files, `-wal` and `-shm`. Put
  an older `.db` beside the newer ones and the database is damaged the moment it is opened.
- Use the same `ONEKNOCK_PEPPER`. With another one the server refuses to start rather than show a list in which
  nobody matches.
- What was claimed or sent after the backup was made is gone. Tell the team, so they check before writing again.

**If the server won't start with "attempt to write a readonly database"** after the disk was full or mounted
read-only: every file in `/var/lib/oneknock` and `/var/lib/oneknock/projects` must belong to `oneknock` and be
writable by it, the `-wal` and `-shm` files included. `chown -R oneknock:oneknock /var/lib/oneknock` puts that right.

## Moving from operator tokens to sign-in

A server started with `--db FILE` keeps one list under operator names. Started with `--accounts DIR` instead, it never
opens that file again: its people would read as free in the new projects, and whoever said stop would be forgotten.
The server warns about this when it starts. Bring the list in as a project:

```
oneknock project adopt OLD.db --accounts /var/lib/oneknock \
  --owner you@example.com --name "Outreach" --as alice=alice@example.com --as bob=bob@example.com
```

`OLD.db` is the file the old server was started with (the warning names it if it is in the same folder). That is a
preview: it lists each operator, how many people they hold, and whom they are handed to. Add `--apply` to do
it. Each address named with `--as` is added to the project and finds its claims and messages under its own name. An
operator left out stays in the list as a name nobody can sign in with; the project's owner can release their unused
claims on the dashboard. The old file is read, never changed, and the old tokens open nothing in the project. Use the
same `ONEKNOCK_PEPPER` as before, then stop the old server and connect each agent again with a token from **People
and agents**.

**Without email.** Replace `--accounts DIR` with `--db FILE` and create a token per person with `oneknock operator add
NAME --db FILE`. That is one list for everybody, with no projects and no sign-in. `oneknock scrub --days N --db FILE`
is the upkeep command there.

`--shared` tells the server that other machines reach it (here, through the proxy). A shared server requires a
sign-in or a token on every call. Without `--accounts` it won't start with no operators, and answers 503 rather than trusting a typed name if the
operators are ever all removed. Without `--shared`, a loopback server with no operators is a single-machine trial;
it refuses requests that arrive through a proxy.

## Alternatives considered

- **A tunnel from one operator's laptop** (for example `cloudflared`). No hosting cost, TLS included. But
  the registry is down whenever that laptop sleeps, and the other operator can then contact nobody. Acceptable
  for a first two-laptop trial, not as the source of truth.
- **Serverless hosting** (Vercel and similar). Functions have no persistent disk, so the SQLite file would not survive. Would need a
  hosted Postgres and a storage rewrite. Not recommended for this version.
- **A shared spreadsheet or Slack list.** Readable by both Claude sessions today, but two writers can both read
  "free" and both write; there is no atomic claim. This is the problem OneKnock exists to solve.

## What it is sized for

- One process. Up to 512 connections at a time (fewer if the system allows it few open files); past that a
  connection is told the server is busy. One visitor has at most 64 requests in hand at once.
- A request has 20 seconds to arrive once it has begun, plus time for its size, however steadily it arrives. Its
  headers are at most 32 KiB. An answer nobody reads is given up on in the same way.
- A request is at most 2 MiB (an import of 5000 rows; the command line sends a longer file in parts) and everything
  else at most 64 KiB. Two imports or exports are worked on at once, eight may be arriving, and each person has one
  at a time. An export is written to disk and sent in pieces, so its size is not held in memory.
- Sign-in: from one network, five codes an hour for one mailbox and thirty in all, and thirty wrong codes an hour;
  to one mailbox, ten codes an hour whoever asks (`+tags` count as the same mailbox); and
  `ONEKNOCK_SIGNUPS_PER_HOUR` codes an hour to addresses that are new. Past that last one, new sign-ups are paused
  and the sign-in page says so. A browser that has signed in before has five codes an hour of its own that nobody
  else can use up. Somebody on a new device can still be held up by a stranger who keeps asking for their address
  from several networks; `oneknock user code` gets them in meanwhile.

## Before real contacts go in

- Decide whether labels are used at all. Without them the registry holds only fingerprints and masked hints.
- Check the retention promise made to people who were contacted and whether keeping fingerprints fits it.
- Agree who may run `import --apply` and `stop`.
