# Shared deployment

Done on 2026-12-26: one server on a VM the team already runs, behind its Caddy with TLS, keyed fingerprints and a daily
backup on the same VM. It runs the version before email sign-in, with a token per operator.

Still to do: move it to email sign-in (it needs an email provider), test from both laptops, import each person's
history, copy backups off the VM, and settle the questions under "Before real contacts go in".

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
| `ONEKNOCK_PEPPER` | A long random value (`openssl rand -hex 32`). Keep a copy off the VM: a backup restored without it matches nobody |
| `ONEKNOCK_PUBLIC_URL` | The `https://` address people use. It goes into the emails |
| `ONEKNOCK_SMTP_URL` | `smtps://user:password@host:465` or `smtp://user:password@host:587`, percent-encoded. Any provider |
| `ONEKNOCK_MAIL_FROM` | `OneKnock <login@example.com>`, an address that provider lets you send from |
| `ONEKNOCK_SIGNUP` | `invite` (the default: only people somebody added) or `open` (any address) |
| `ONEKNOCK_HOSTED` | `1` only for the public service: shows its site, terms and plans |
| `ONEKNOCK_CHECKOUT_URL`, `ONEKNOCK_REPO_URL` | Hosted only: the payment link and the public code. Until they are set, the page asks people to write in and doesn't mention the code |

On an Ubuntu VM, as root, with this repository's `src/` and `deploy/` copied to `/opt/oneknock`:

```
useradd --system --shell /usr/sbin/nologin oneknock
install -d -o oneknock -g oneknock -m 700 /var/lib/oneknock
sudo -u oneknock PYTHONPATH=/opt/oneknock/src python3 -m oneknock.cli user add you@example.com --accounts /var/lib/oneknock
cp /opt/oneknock/deploy/oneknock*.{service,timer} /etc/systemd/system/ && systemctl daemon-reload
systemctl enable --now oneknock.service oneknock-backup.timer
```

- Always run `user` as the `oneknock` user: files created by root would lock the server out of its database.
- The first person signs in, creates a project and adds the others on the dashboard.
- The proxy must pass the original `Host` header and add the visitor's address to `X-Forwarded-For`. Caddy does both.
- For off-machine backups put `BACKUP_SAS_URL=` (a write-only Azure container URL) in `/etc/oneknock-backup.env`.

**Without email.** Replace `--accounts DIR` with `--db FILE` and create a token per person with `oneknock operator add
NAME --db FILE`. That is one list for everybody, with no projects and no sign-in.

`--shared` tells the server that other machines reach it (here, through the proxy). A shared server requires a
sign-in or a token on every call. Without `--accounts` it won't start with no operators, and answers 503 rather than trusting a typed name if the
operators are ever all removed. Without `--shared`, a loopback server with no operators is a single-machine trial;
it refuses requests that arrive through a proxy. This arrangement is covered by tests and is how the deployed
server runs.

## Alternatives considered

- **A tunnel from one operator's laptop** (for example `cloudflared`). No hosting cost, TLS included. But
  the registry is down whenever that laptop sleeps, and the other operator can then contact nobody. Acceptable
  for a first two-laptop trial, not as the source of truth.
- **Serverless hosting** (Vercel and similar). Functions have no persistent disk, so the SQLite file would not survive. Would need a
  hosted Postgres and a storage rewrite. Not recommended for this version.
- **A shared spreadsheet or Slack list.** Readable by both Claude sessions today, but two writers can both read
  "free" and both write; there is no atomic claim. This is the problem OneKnock exists to solve.

## Before real contacts go in

- Decide whether labels are used at all. Without them the registry holds only fingerprints and masked hints.
- Check the retention promise made to people who were contacted and whether keeping fingerprints fits it.
- Agree who may run `import --apply` and `stop`.
