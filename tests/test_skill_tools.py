import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestDoctor(unittest.TestCase):
    def test_run_checks_structure(self):
        import doctor
        res = doctor.run_checks(base_dir=str(REPO_ROOT), check_network=False, check_cookies=False)
        self.assertIsInstance(res["ok"], bool)
        self.assertIn("python", res)
        self.assertIn("modules", res)
        self.assertIn("scripts", res)
        self.assertIn("missing_required", res)
        self.assertIn("missing_optional", res)
        self.assertTrue(all(s["ok"] for s in res["scripts"]))
        mods = {m["name"]: m for m in res["modules"]}
        self.assertTrue(mods["curl_cffi"]["required"])
        self.assertTrue(mods["browser_cookie3"]["required"])
        self.assertFalse(mods["playwright"]["required"])

    def test_check_scripts_missing_dir(self):
        import doctor
        with tempfile.TemporaryDirectory() as d:
            items = doctor.check_scripts(d)
            self.assertTrue(items)
            self.assertTrue(all(not it["ok"] for it in items))

    def test_run_checks_missing_base_dir_not_ok(self):
        import doctor
        with tempfile.TemporaryDirectory() as d:
            res = doctor.run_checks(base_dir=d, check_network=False, check_cookies=False)
            self.assertFalse(res["ok"])

    def test_doctor_json_output(self):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "doctor.py"),
             "--json", "--skip-network", "--skip-cookies"],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        data = json.loads(proc.stdout)
        self.assertIn("modules", data)
        self.assertIn("scripts", data)

    def test_format_report_contains_markers(self):
        import doctor
        res = doctor.run_checks(base_dir=str(REPO_ROOT), check_network=False, check_cookies=False)
        report = doctor.format_report(res)
        self.assertIn("[OK]", report)
        self.assertIn("Python", report)
