#!/usr/bin/env bash
# One archive a day with a consistent, checked copy of every live database, kept 14 days. With BACKUP_SAS_URL in
# /etc/oneknock-backup.env (a write-only SAS URL for an Azure blob container) each archive also leaves the machine.
set -euo pipefail
umask 077                                   # the archive holds every list: readable by this user only
export COPYFILE_DISABLE=1                   # macOS tar would add a "._" twin for every file
dir=${ONEKNOCK_DATA:-/var/lib/oneknock}
f="$dir/backups/oneknock-$(date -u +%F).tar.gz"
mkdir -p "$dir/backups"
# what a run that was killed part-way left behind (full uncompressed copies), once it is clearly not still running
find "$dir/backups" -maxdepth 1 -name '.tmp-*' -mmin +120 -exec rm -rf -- {} +
tmp=$(mktemp -d "$dir/backups/.tmp-XXXXXX")
trap 'rm -rf -- "$tmp" "$tmp.tar.gz"' EXIT
python3 -c 'import pathlib, sqlite3, sys, urllib.parse
src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
found = [*src.glob("*.db"), *src.glob("projects/*.db")]
assert found, "no database to back up"
for db in found:
    to = out / db.relative_to(src)
    to.parent.mkdir(exist_ok=True)
    try:                # read-only: a plain open would make a deleted project an empty file again
        a = sqlite3.connect("file:" + urllib.parse.quote(str(db.resolve())) + "?mode=ro", uri=True)
        b = sqlite3.connect(to)
        a.backup(b)
    except sqlite3.OperationalError:
        if db.exists():
            raise
        to.unlink(missing_ok=True)      # a project deleted while the backup ran: nothing of it to keep
        continue
    assert b.execute("PRAGMA integrity_check").fetchone()[0] == "ok", db
    b.close()' "$dir" "$tmp"
# On two lines: joined with &&, a failed tar (a full disk) did not stop the script, which went on to delete the
# old archives and report success.
tar -czf "$tmp.tar.gz" -C "$tmp" .
mv "$tmp.tar.gz" "$f"
find "$dir/backups" -maxdepth 1 -name 'oneknock-*' -mtime +14 -delete        # only once today's archive is in place
if [[ -n "${BACKUP_SAS_URL:-}" ]]; then      # the URL goes in on stdin, so it never shows in the process list
  printf 'url = "%s/%s?%s"\n' "${BACKUP_SAS_URL%%\?*}" "$(basename "$f")" "${BACKUP_SAS_URL#*\?}" |
    curl -fsS --max-time 900 -K - -X PUT -H "x-ms-blob-type: BlockBlob" --data-binary "@$f"
fi
