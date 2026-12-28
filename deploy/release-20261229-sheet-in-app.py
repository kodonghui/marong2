"""Prepare and apply the 20261229 sheet-in-app release on the Marong server.

Run as root with a tar archive made from the reviewed release commit. This
script never starts or restarts marong-app; the operator waits for idle time.

    python3 release-20261229-sheet-in-app.py check BUNDLE.tar
    python3 release-20261229-sheet-in-app.py db-backup BUNDLE.tar
    MARONG_SHEET_FRIENDS='…' MARONG_SHEET_SINCE='…' \
      python3 release-20261229-sheet-in-app.py apply BUNDLE.tar

The Apps Script URL must already be in /etc/marong-app/sheet-url.conf with
root:root 0600. Values, messages, names, and URL contents are never printed.
"""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tarfile


RELEASE = "20261229-sheet-in-app"
APP_ROOT = Path("/opt/marong-app")
LEGACY_ROOT = Path("/opt/marong")
DROPIN = Path("/etc/systemd/system/marong-app.service.d/zzzzzzzzzzz-sheet.conf")
URL_FILE = Path("/etc/marong-app/sheet-url.conf")
LEGACY_UNITS = (
    "marong-sheet.service",
    "marong-sheet.timer",
    "marong-sheet-ask.service",
    "marong-sheet-ask.timer",
)
FILES = (
    ("run_app.py", APP_ROOT / "run_app.py"),
    ("marong/report_tabs.py", APP_ROOT / "marong/report_tabs.py"),
    ("marong/sheet_sync.py", APP_ROOT / "marong/sheet_sync.py"),
    ("marong/work_loops.py", APP_ROOT / "marong/work_loops.py"),
    ("tools/report.py", LEGACY_ROOT / "tools/report.py"),
    ("marong/changelog/20261229-sheet-in-app.json",
     APP_ROOT / "marong/changelog/20261229-sheet-in-app.json"),
)
# Filled from the reviewed tree. The release script rejects any other bundle.
EXPECTED = {
    "run_app.py": "dd795f11f955d872a6f833e9cc6dc3e0a52fd0092fc96e5e2540ad35ab7c91c7",
    "marong/report_tabs.py": "7a5181ed33a4a0b79091ce55fc40674071af66f306f48b228f8b9e8fed7ff5e7",
    "marong/sheet_sync.py": "f074718fec6f1116b04bc3b1915e3882a2499e522e31e53d39ccea826f705708",
    "marong/work_loops.py": "251c50fcf6409f3a8441adde9bc1dada923462bd64a04b38a017385dab621b56",
    "tools/report.py": "f44dcd002c1ac8b0a3925f19ce87bb6ae7e2d3c5a469c09dd62f772908e06fc9",
    "marong/changelog/20261229-sheet-in-app.json": "eabe73f9085fa1cb70a4a7e673651b8f33c366db0cb7607a71f03b65032a07cf",
}


def fail(message):
    raise SystemExit("STOP: " + message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def backup_dir():
    owner = os.environ.get("SUDO_USER") or "root"
    return Path(pwd.getpwnam(owner).pw_dir) / "marong-deploy" / RELEASE


def require_root():
    if os.geteuid() != 0:
        fail("run as root")


def read_bundle(path):
    if not path or not Path(path).is_file():
        fail("give the reviewed git archive")
    found = {}
    with tarfile.open(path) as archive:
        members = {item.name: item for item in archive.getmembers() if item.isfile()}
        for source, _ in FILES:
            item = members.get(source)
            if item is None:
                fail("bundle is missing " + source)
            data = archive.extractfile(item).read()
            if sha(data) != EXPECTED[source]:
                fail("bundle hash mismatch for " + source)
            found[source] = data
    return found


def unit_state(name):
    try:
        result = subprocess.run(["systemctl", "is-enabled", name], capture_output=True, text=True)
    except FileNotFoundError:
        return "unavailable"
    return result.stdout.strip() or "not-found"


def status(bundle):
    read_bundle(bundle)
    output = []
    for source, target in FILES:
        current = sha(target.read_bytes())[:16] if target.is_file() else "absent"
        output.append({"path": str(target), "current": current, "release": EXPECTED[source][:16]})
    print(json.dumps({"files": output,
                      "dropin": "present" if DROPIN.exists() else "absent",
                      "url_file": "configured" if URL_FILE.exists() else "absent",
                      "legacy_units": {name: unit_state(name) for name in LEGACY_UNITS}}, sort_keys=True))


def validate_url_file():
    try:
        stat = URL_FILE.stat()
        text = URL_FILE.read_text(encoding="utf-8")
    except OSError:
        fail("sheet URL file is missing or unreadable")
    if stat.st_uid != 0 or stat.st_gid != 0 or stat.st_mode & 0o777 != 0o600:
        fail("sheet URL file must be root:root 0600")
    if not re.fullmatch(r"SHEET_URL=https://script\.google\.com/macros/s/[^/]+/exec\n?", text):
        fail("sheet URL file has an invalid shape")


def deployment_config():
    friends = (os.environ.get("MARONG_SHEET_FRIENDS") or "").strip()
    since = (os.environ.get("MARONG_SHEET_SINCE") or "").strip()
    if not re.fullmatch(r"[0-9]+(?: [0-9]+)*", friends):
        fail("MARONG_SHEET_FRIENDS is missing or invalid")
    try:
        parsed = datetime.fromisoformat(since)
    except ValueError:
        fail("MARONG_SHEET_SINCE is invalid")
    if parsed.tzinfo is None:
        fail("MARONG_SHEET_SINCE needs a timezone")
    return friends, since


def put(path, data, *, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stat = path.stat()
        uid, gid, permissions = stat.st_uid, stat.st_gid, stat.st_mode & 0o777
    else:
        stat = path.parent.stat()
        uid, gid, permissions = stat.st_uid, stat.st_gid, 0o644
    temporary = path.with_name(path.name + "." + RELEASE + ".new")
    temporary.write_bytes(data)
    os.chown(temporary, uid, gid)
    os.chmod(temporary, permissions if mode is None else mode)
    os.replace(temporary, path)


def make_backup():
    folder = backup_dir()
    if (folder / "state.json").exists():
        fail("backup already exists")
    (folder / "files").mkdir(parents=True, mode=0o700)
    state = {"files": {}, "units": {name: unit_state(name) for name in LEGACY_UNITS},
             "dropin": DROPIN.exists()}
    for _, target in FILES:
        relative = str(target).lstrip("/")
        state["files"][str(target)] = target.exists()
        if target.exists():
            saved = folder / "files" / relative
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
    for path in [DROPIN, *(Path("/etc/systemd/system") / name for name in LEGACY_UNITS)]:
        if path.exists():
            saved = folder / "files" / str(path).lstrip("/")
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
    (folder / "state.json").write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.chmod(folder / "state.json", 0o600)
    return folder


def db_backup(bundle):
    require_root()
    read_bundle(bundle)
    folder = backup_dir()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = folder / "marong-before.dump"
    if target.exists():
        fail("database backup already exists")
    result = subprocess.run(["runuser", "-u", "postgres", "--", "pg_dump", "-Fc", "-f", str(target), "marong"])
    if result.returncode:
        fail("pg_dump failed")
    os.chmod(target, 0o600)
    print("db_backup=ok path=" + str(target))


def apply(bundle):
    require_root()
    contents = read_bundle(bundle)
    validate_url_file()
    friends, since = deployment_config()
    folder = make_backup()
    subprocess.run(["systemctl", "disable", "--now", "marong-sheet.timer", "marong-sheet-ask.timer"],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for name in LEGACY_UNITS:
        path = Path("/etc/systemd/system") / name
        if path.exists():
            path.rename(folder / (name + ".retired"))
    for source, target in FILES:
        put(target, contents[source])
    dropin = ("[Service]\nEnvironmentFile=-/etc/marong-app/sheet-url.conf\n"
              "Environment=MARONG_SHEET=0\n"
              f'Environment="MARONG_SHEET_FRIENDS={friends}"\n'
              f'Environment="MARONG_SHEET_SINCE={since}"\n').encode()
    put(DROPIN, dropin, mode=0o644)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    print("apply=ok backup=" + str(folder) + " mode=off restart=not-run")


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("check", "db-backup", "apply"):
        fail("usage: check|db-backup|apply BUNDLE.tar")
    action, bundle = sys.argv[1:]
    if action == "check":
        status(bundle)
    elif action == "db-backup":
        db_backup(bundle)
    else:
        apply(bundle)


if __name__ == "__main__":
    main()
