"""Recoverably roll back the 20261229 sheet-in-app release.

This restores backed-up code and the prior drop-in, leaves the app stopped or
running as it was, and does not restart it. Retired standalone sheet timers
remain disabled because enabling them could overwrite preserved tabs.
"""

import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess


RELEASE = "20261229-sheet-in-app"
DROPIN = Path("/etc/systemd/system/marong-app.service.d/zzzzzzzzzzz-sheet.conf")
URL_FILE = Path("/etc/marong-app/sheet-url.conf")


def fail(message):
    raise SystemExit("STOP: " + message)


def backup_dir():
    owner = os.environ.get("SUDO_USER") or "root"
    return Path(pwd.getpwnam(owner).pw_dir) / "marong-deploy" / RELEASE


def main():
    if os.geteuid() != 0:
        fail("run as root")
    folder = backup_dir()
    try:
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        fail("release backup is missing")
    rolled = folder / "rolled-back"
    rolled.mkdir(mode=0o700, exist_ok=True)
    for target_text, existed in state["files"].items():
        target = Path(target_text)
        saved = folder / "files" / str(target).lstrip("/")
        if existed:
            if not saved.is_file():
                fail("backup file is missing for " + str(target))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, target)
        elif target.exists():
            destination = rolled / str(target).lstrip("/")
            destination.parent.mkdir(parents=True, exist_ok=True)
            target.rename(destination)
    saved_dropin = folder / "files" / str(DROPIN).lstrip("/")
    if state.get("dropin"):
        shutil.copy2(saved_dropin, DROPIN)
    elif DROPIN.exists():
        DROPIN.rename(rolled / DROPIN.name)
    if URL_FILE.exists():
        URL_FILE.rename(rolled / URL_FILE.name)
    subprocess.run(["systemctl", "disable", "--now", "marong-sheet.timer", "marong-sheet-ask.timer"],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    print("rollback=ok backup=" + str(folder) + " restart=not-run legacy_timers=disabled")


if __name__ == "__main__":
    main()
