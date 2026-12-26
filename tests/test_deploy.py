"""The backup script, run for real against a throwaway folder. systemd and Caddy are not available to the tests."""
import os
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from oneknock.accounts import Accounts
from oneknock.registry import Registry

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "backup.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("tar")), reason="needs bash and tar")


def _data(tmp_path):
    data = tmp_path / "data"
    acc = Accounts(data)
    project = acc.new_project(acc.add_user("owner@example.org"), "List")
    acc.registry(project).claim("owner@example.org", {"email": "asha.rao@example.org"}, "email", label="Asha Rao")
    Registry(data / "registry.db").claim("alice", {"email": "ben.okoro@example.org"}, "email")
    return data, project["id"]


def _run(data, path=None):
    env = {"PATH": path or os.environ["PATH"], "ONEKNOCK_DATA": str(data)}
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env, timeout=120)


def test_a_backup_holds_every_database_and_each_one_opens(tmp_path):
    data, pid = _data(tmp_path)
    got = _run(data)
    assert got.returncode == 0, got.stderr
    archives = sorted((data / "backups").glob("oneknock-*.tar.gz"))
    assert len(archives) == 1 and stat.S_IMODE(archives[0].stat().st_mode) == 0o600
    assert not list((data / "backups").glob(".tmp-*"))
    out = tmp_path / "restored"
    with tarfile.open(archives[0]) as t:
        t.extractall(out, filter="data")
    names = sorted(str(p.relative_to(out)) for p in out.rglob("*.db"))
    assert names == ["accounts.db", f"projects/{pid}.db", "registry.db"]
    for name in names:
        assert sqlite3.connect(out / name).execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    restored = Registry(out / "projects" / f"{pid}.db")
    assert restored.check({"email": "asha.rao@example.org"}, viewer="someone@example.org")["verdict"] == "taken"


def test_a_backup_that_fails_says_so_and_keeps_the_old_archives(tmp_path):
    """tar and mv were joined with &&, which set -e does not stop on: the old archives were deleted and the run
    reported success."""
    data, _ = _data(tmp_path)
    (data / "backups").mkdir()
    old = data / "backups" / "oneknock-2026-11-01.tar.gz"
    old.write_bytes(b"an older archive")
    month_ago = time.time() - 30 * 86400
    os.utime(old, (month_ago, month_ago))
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "tar").write_text("#!/bin/sh\necho 'tar: write error: No space left on device (simulated)' >&2\nexit 2\n")
    (fake / "tar").chmod(0o755)
    got = _run(data, f"{fake}:{os.environ['PATH']}")
    assert got.returncode != 0 and "No space left" in got.stderr
    assert old.exists() and not list((data / "backups").glob(".tmp-*"))
    assert _run(data).returncode == 0 and not old.exists()          # a good run prunes it


def test_an_empty_data_folder_is_a_failure_not_an_empty_backup(tmp_path):
    (tmp_path / "data").mkdir()
    got = _run(tmp_path / "data")
    assert got.returncode != 0 and "no database to back up" in got.stderr
