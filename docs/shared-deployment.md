# Shared deployment: what remains before two laptops use one registry

Nothing here has been done. No server is exposed, no token exists, no DNS record or VM has been touched.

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

Sketch of the run command and proxy route (untested; Docker is not installed on the build machine):

```
# on the VM
PYTHONPATH=/opt/oneknock/src python3 -m oneknock.cli serve --shared --db /var/lib/oneknock/registry.db --host 127.0.0.1 --port 8787

# Caddyfile
knock.example.com {
    reverse_proxy 127.0.0.1:8787
}
```

`--shared` tells the server that other machines reach it (here, through the proxy). A shared server requires a
token on every call, won't start with no operators, and answers 503 rather than trusting a typed name if the
operators are ever all removed. Without `--shared`, a loopback server with no operators is a single-machine trial;
it refuses requests that arrive through a proxy. This arrangement is covered by tests but has not been run on a
real host.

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
