# Repository guide

OneKnock is a shared outreach registry: claim a person before contacting them, to help a team and its AI agents
avoid contacting the same person twice. Read [README.md](README.md) first, then [docs/design.md](docs/design.md).

## Commands

- Tests: `python3 -m pytest -q` (standard library plus pytest; no install step)
- Run: `PYTHONPATH=src python3 -m oneknock.cli serve`, then <http://127.0.0.1:8787>
- One test: `python3 -m pytest tests/test_registry.py::test_name`
- The dashboard is plain JavaScript with no build step: `node --check src/oneknock/web/app.js`. No inline script or
  style: the server's policy blocks them. How the pages are drawn is in [docs/design.md](docs/design.md)

## Rules

- Work on a branch named `feat/…`, `fix/…`, `docs/…` or `chore/…`; don't commit to `main`.
- Conventional Commits (`feat(registry): …`), imperative summary, no trailers.
- Standard library only at runtime. Don't add dependencies.
- Tests use invented people on `example.org` and temporary databases. Never commit a real contact, a registry
  database, a token or a `.env`.
- Only the server decides a claim. The CLI's outreach commands, the dashboard and the Claude tools are HTTP clients
  of it. The upkeep commands (`user`, `project`, `operator`, `scrub`) open the databases themselves, on the server's
  machine.
- Identity: a strong identifier matches exactly, with only provider-guaranteed rewriting. A name never links two
  records; ambiguity returns `possible_match` or `review` for a person to settle. Add a regression test with any
  change to `identity.py` or the matching in `registry.py`.
- Every write to the registry goes through `Registry._tx()` (`BEGIN IMMEDIATE`).
