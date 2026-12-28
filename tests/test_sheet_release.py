"""Serverless checks for the sheet-in-app release and rollback scripts."""

from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(data):
    return hashlib.sha256(data).hexdigest()


class SheetReleaseTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.release = load_script("sheet_release", ROOT / "deploy/release-20261229-sheet-in-app.py")
        self.rollback = load_script("sheet_rollback", ROOT / "deploy/rollback-20261229-sheet-in-app.py")
        self.old = b"reviewed baseline\n"
        self.new = b"reviewed release\n"
        self.existing = self.root / "app/existing.py"
        self.created = self.root / "app/created.py"
        self.existing.parent.mkdir(parents=True)
        self.existing.write_bytes(self.old)
        self.bundle = self.root / "release.tar"
        source = self.root / "existing.py"
        source.write_bytes(self.new)
        created_source = self.root / "created.py"
        created_source.write_bytes(self.new)
        with tarfile.open(self.bundle, "w") as archive:
            archive.add(source, arcname="existing.py")
            archive.add(created_source, arcname="created.py")
        self.files = (("existing.py", self.existing), ("created.py", self.created))
        self.backup = self.root / "backup"
        self.dropin = self.root / "systemd/sheet.conf"
        self.url_file = self.root / "etc/sheet-url.conf"
        self.url_file.parent.mkdir(parents=True)
        self.url_file.write_text("SHEET_URL=https://script.google.com/macros/s/test/exec\n", encoding="utf-8")
        self.url_file.chmod(0o600)
        self.release.FILES = self.files
        self.release.APP_ROOT = self.root / "app"
        self.release.EXPECTED = {name: digest(self.new) for name, _ in self.files}
        self.release.BASELINE = {"existing.py": digest(self.old), "created.py": None}
        self.release.DROPIN = self.dropin
        self.release.URL_FILE = self.url_file
        self.release.LEGACY_UNITS = ()
        self.release.backup_dir = lambda: self.backup
        self.rollback.DROPIN = self.dropin
        self.rollback.URL_FILE = self.url_file
        self.rollback.backup_dir = lambda: self.backup

    def tearDown(self):
        self.temp.cleanup()

    def test_status_stops_on_nonbaseline_file(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.release.status(self.bundle)
        status = json.loads(output.getvalue())
        self.assertTrue(all(item["baseline_ok"] for item in status["files"]))
        self.existing.write_bytes(b"server-only change\n")
        with self.assertRaisesRegex(SystemExit, "differ from main c22b3ff"):
            self.release.status(self.bundle)

    def test_legacy_report_is_replaced_in_the_app_tree(self):
        production = load_script("sheet_release_paths", ROOT / "deploy/release-20261229-sheet-in-app.py")
        targets = dict(production.FILES)
        self.assertEqual(targets["tools/report.py"], production.APP_ROOT / "tools/report.py")
        self.assertEqual(production.EXPECTED,
                         {name: digest((ROOT / name).read_bytes()) for name, _ in production.FILES})

    def test_import_uses_active_service_values_and_failure_names_rollback(self):
        production = load_script("sheet_release_import", ROOT / "deploy/release-20261229-sheet-in-app.py")
        service = (ROOT / "deploy/marong-app.service").read_text(encoding="utf-8")
        service_python = next(line.split("=", 1)[1].split()[0] for line in service.splitlines()
                              if line.startswith("ExecStart="))
        service_pythonpath = next(line.split("=", 2)[2] for line in service.splitlines()
                                  if line.startswith("Environment=PYTHONPATH="))
        expected = ["runuser", "-u", "marong", "--", "env", f"PYTHONPATH={service_pythonpath}",
                    service_python, "-c", "import run_app"]
        values = {"ExecStart": f"{{ path={service_python} ; argv[]={service_python} /opt/marong-app/run_app.py ; }}",
                  "User": "marong", "Environment": f"SAFE=not-printed PYTHONPATH={service_pythonpath}"}

        def run(command, **kwargs):
            if command[:3] == ["systemctl", "show", "marong-app"]:
                return SimpleNamespace(returncode=0, stdout=values[command[4]])
            self.assertEqual(command, expected)
            return SimpleNamespace(returncode=1, stdout="")

        with patch.object(production.subprocess, "run", side_effect=run):
            runtime = production.import_runtime()
            with self.assertRaisesRegex(SystemExit, "rollback-20261229-sheet-in-app.py"):
                production.verify_server_import(Path("/staged/app"), runtime, rollback=True)

    def test_apply_and_rollback_in_temporary_tree(self):
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            return SimpleNamespace(returncode=0, stdout="")

        with patch.dict(os.environ, {"MARONG_SHEET_FRIENDS": "7", "MARONG_SHEET_SINCE": "2026-12-26T15:40:08+09:00"}), \
             patch.object(self.release, "require_root"), \
             patch.object(self.release, "verify_server_import") as imported, \
             patch.object(self.release, "import_runtime", return_value=("marong", "/python", "/vendor")), \
             patch.object(self.release.subprocess, "run", side_effect=run):
            self.release.apply(self.bundle)
        self.assertEqual(self.existing.read_bytes(), self.new)
        self.assertEqual(self.created.read_bytes(), self.new)
        self.assertIn("Environment=MARONG_SHEET=0", self.dropin.read_text(encoding="utf-8"))
        self.assertEqual(imported.call_count, 2)
        self.assertNotEqual(imported.call_args_list[0].args[0], self.release.APP_ROOT)
        self.assertEqual(imported.call_args_list[1].args[0], self.release.APP_ROOT)
        self.assertEqual(imported.call_args_list[1].kwargs, {"rollback": True})
        self.assertTrue((self.backup / "state.json").is_file())

        with patch.object(self.rollback.os, "geteuid", return_value=0), \
             patch.object(self.rollback.subprocess, "run", side_effect=run):
            self.rollback.main()
        self.assertEqual(self.existing.read_bytes(), self.old)
        self.assertFalse(self.created.exists())
        self.assertFalse(self.dropin.exists())
        self.assertFalse(self.url_file.exists())
        self.assertTrue(any(command[:2] == ["systemctl", "daemon-reload"] for command in commands))


if __name__ == "__main__":
    unittest.main()
