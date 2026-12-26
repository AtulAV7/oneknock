# Shared deployment

Done on 2026-12-26: one server on a VM the team already runs, behind its Caddy with TLS, a token for each of the two
operators, keyed fingerprints, and a daily backup on the same VM.

Still to do: give the second operator their token and test from both laptops, import each operator's history, copy
backups off the VM, and settle the questions under "Before real contacts go in".

## What the shared setup needs

1. **One always-on host** running one `oneknock serve --shared` process with one database file on a persistent disk.
2. **TLS in front.** The server speaks plain HTTP and refuses to listen beyond localhost unless started with
   `--behind-tls`.
3. **A token per operator**, created on the host with `oneknock operator add NAME` and handed over privately.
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
| Create one operator per person on the VM; pass each token privately | Same | Run `oneknock operator add` twice |
| Optional: set `ONEKNOCK_PEPPER` so fingerprints are keyed | Same | A random value kept only on the VM |
| Add the database file to an off-VM backup | Same | Backup storage access |
| Each operator: set `ONEKNOCK_URL` and `ONEKNOCK_TOKEN`, register the Claude tools ([claude.md](claude.md)) | Each operator | Their token |
| Verify from both laptops: claim the same test person at once; exactly one is granted | Both | Five minutes together |
| Import history: preview on each laptop, resolve the review rows, then apply | Each operator | Their own CSV of past outreach |

## Installing it

The files are in `deploy/`: `oneknock.service` (the server, as its own locked-down user), `oneknock-backup.service` and
`.timer` (a daily checked copy, kept 14 days), and `oneknock.caddy` (the TLS route). On an Ubuntu VM, as root, with
this repository's `src/` and `deploy/` copied to `/opt/oneknock`:

```
useradd --system --shell /usr/sbin/nologin oneknock
install -d -o oneknock -g oneknock -m 700 /var/lib/oneknock
(umask 077; printf 'ONEKNOCK_BIND=127.0.0.1\nONEKNOCK_PEPPER=%s\n' "$(openssl rand -hex 32)" > /etc/oneknock.env)
sudo -u oneknock PYTHONPATH=/opt/oneknock/src python3 -m oneknock.cli operator add NAME --db /var/lib/oneknock/registry.db
cp /opt/oneknock/deploy/oneknock*.{service,timer} /etc/systemd/system/ && systemctl daemon-reload
systemctl enable --now oneknock.service oneknock-backup.timer
```

- Always run `operator` as the `oneknock` user: files created by root would lock the server out of its database.
- `ONEKNOCK_BIND` is `127.0.0.1` when the proxy is on the same machine, or the VM's private address when it isn't.
- Keep a copy of the pepper off the VM. A backup restored without it matches nobody.
- For off-machine backups put `BACKUP_SAS_URL=` (a write-only Azure container URL) in `/etc/oneknock-backup.env`.

`--shared` tells the server that other machines reach it (here, through the proxy). A shared server requires a
token on every call, won't start with no operators, and answers 503 rather than trusting a typed name if the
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
