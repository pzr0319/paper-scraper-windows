import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class TestDoctor(unittest.TestCase):
    def test_run_checks_structure(self):
        import doctor
        res = doctor.run_checks(base_dir=str(SCRIPTS_DIR), check_network=False, check_cookies=False)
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
            [sys.executable, str(SCRIPTS_DIR / "doctor.py"),
             "--json", "--skip-network", "--skip-cookies"],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        data = json.loads(proc.stdout)
        self.assertIn("modules", data)
        self.assertIn("scripts", data)

    def test_doctor_json_ascii_safe_without_utf8_env(self):
        env = {
            k: v for k, v in os.environ.items()
            if k.upper() not in ("PYTHONIOENCODING", "PYTHONUTF8")
        }
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "doctor.py"),
             "--json", "--skip-network", "--skip-cookies"],
            capture_output=True, env=env, timeout=60)
        text = proc.stdout.decode("utf-8")  # 严格 UTF-8 解码，GBK 字节会失败
        data = json.loads(text)
        self.assertIn("modules", data)
        self.assertIn("scripts", data)
        self.assertTrue(proc.stdout.isascii())

    def test_probe_network_redacts_proxy_credentials(self):
        import doctor
        proxy = "http://alice:secretpw@127.0.0.1:7897"
        label = f"VPN/代理网络 — 通过 {proxy}（来源: 环境变量 HTTPS_PROXY）"
        fake = types.SimpleNamespace(
            _detect_network_mode=lambda verbose=False: (proxy, label, None))
        with mock.patch.dict(sys.modules, {"cdp_scraper": fake}):
            res = doctor._probe_network()
            report = doctor.format_report({"network": res})
        self.assertEqual(res["proxy"], "http://***@127.0.0.1:7897")
        self.assertNotIn("alice", res["proxy"])
        self.assertNotIn("secretpw", res["proxy"])
        self.assertNotIn("alice", res["label"])
        self.assertNotIn("secretpw", res["label"])
        self.assertNotIn("alice", report)
        self.assertNotIn("secretpw", report)

    def test_format_report_contains_markers(self):
        import doctor
        res = doctor.run_checks(base_dir=str(SCRIPTS_DIR), check_network=False, check_cookies=False)
        report = doctor.format_report(res)
        self.assertIn("[OK]", report)
        self.assertIn("Python", report)


class TestSetupEnv(unittest.TestCase):
    def test_build_install_commands_full(self):
        import setup_env
        fake = {"missing_required": ["curl_cffi"], "missing_optional": ["playwright"]}
        cmds = setup_env.build_install_commands(fake, include_playwright=True)
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0][0], sys.executable)
        self.assertEqual(cmds[0][1:4], ["-m", "pip", "install"])
        self.assertEqual(cmds[0][4], "-r")
        self.assertTrue(cmds[0][5].endswith("requirements.txt"))
        self.assertEqual(cmds[1][-1], "playwright")

    def test_build_install_commands_no_playwright(self):
        import setup_env
        fake = {"missing_required": ["curl_cffi"], "missing_optional": ["playwright"]}
        cmds = setup_env.build_install_commands(fake, include_playwright=False)
        self.assertEqual(len(cmds), 1)

    def test_build_install_commands_nothing_missing(self):
        import setup_env
        fake = {"missing_required": [], "missing_optional": []}
        self.assertEqual(setup_env.build_install_commands(fake), [])

    def test_dry_run_prints_without_installing(self):
        import setup_env
        fake = {"ok": False, "missing_required": ["curl_cffi"], "missing_optional": ["playwright"]}
        buf = io.StringIO()
        with mock.patch.object(setup_env.doctor, "run_checks", return_value=fake), \
             mock.patch("setup_env.subprocess.run") as mrun, \
             contextlib.redirect_stdout(buf):
            rc = setup_env.main(["--dry-run"])
        mrun.assert_not_called()
        self.assertEqual(rc, 0)
        self.assertIn("-m pip install -r", buf.getvalue())

    def test_confirm_no_skips_install(self):
        import setup_env
        fake = {"ok": False, "missing_required": ["curl_cffi"], "missing_optional": []}
        with mock.patch.object(setup_env.doctor, "run_checks", return_value=fake), \
             mock.patch("builtins.input", return_value="n"), \
             mock.patch("setup_env.subprocess.run") as mrun, \
             contextlib.redirect_stdout(io.StringIO()):
            rc = setup_env.main([])
        mrun.assert_not_called()
        self.assertEqual(rc, 1)


class TestSkillDocs(unittest.TestCase):
    def test_skill_frontmatter_and_references(self):
        text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        fm = text.split("---", 2)[1]
        self.assertIn("name: paper-scraper", fm)
        self.assertIn("description:", fm)
        for kw in ("ScienceDirect", "INFORMS", "本地", "网页端", "不适用"):
            self.assertIn(kw, fm)
        for ref in ("doctor.py", "setup_env.py", "references/troubleshooting.md",
                    "--priority", "--output", "--proxy", "--filename",
                    '"<skill_dir>/', "date-asc", "不得替使用者预设", "开发者自测"):
            self.assertIn(ref, text)

    def test_troubleshooting_exists(self):
        p = REPO_ROOT / "references" / "troubleshooting.md"
        self.assertTrue(p.exists())
        text = p.read_text(encoding="utf-8")
        for kw in ("403", "Cloudflare", "browser_cookie3", "Playwright", "doctor.py", "setup_env.py"):
            self.assertIn(kw, text)


class TestReadmeSkillSection(unittest.TestCase):
    def test_readme_skill_section(self):
        zh = (REPO_ROOT / "README_zh.md").read_text(encoding="utf-8")
        en = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("作为 Claude Skill 使用", zh)
        self.assertIn("~/.claude/skills/paper-scraper", zh)
        self.assertIn("不支持", zh)
        self.assertIn("Using as a Claude Skill", en)
        self.assertIn("~/.claude/skills/paper-scraper", en)
        self.assertIn("not supported", en)


class TestSorting(unittest.TestCase):
    def test_sd_sort_results_desc_asc_and_reject(self):
        import sd_scraper
        rows = [
            {"date": "2020-01-01", "year": "2020"},
            {"date": "2022-05-01", "year": "2022"},
            {"date": "", "year": "2019"},
            {"date": "2021-03-01", "year": "2021"},
        ]
        desc = [r["date"] or r["year"] for r in sd_scraper._sort_results(rows, "date")]
        self.assertEqual(desc, ["2022-05-01", "2021-03-01", "2020-01-01", "2019"])
        asc = [r["date"] or r["year"] for r in sd_scraper._sort_results(rows, "date-asc")]
        self.assertEqual(asc, ["2019", "2020-01-01", "2021-03-01", "2022-05-01"])
        self.assertEqual(sd_scraper._sort_results(rows, "relevance"), rows)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(sd_scraper._reject_unsupported_sort("date-asc"))
            self.assertFalse(sd_scraper._reject_unsupported_sort("date"))

    def test_english_sd_has_sorting_helpers(self):
        import sd_scraper_en
        rows = [{"date": "2020-01-01"}, {"date": "2022-01-01"}]
        self.assertEqual(
            [r["date"] for r in sd_scraper_en._sort_results(rows, "date-asc")],
            ["2020-01-01", "2022-01-01"])

    def test_informs_sort_results_and_platform_mapping(self):
        import informs_scraper_en
        rows = [{"year": "2020"}, {"year": "2023"}, {"year": "2021"}]
        self.assertEqual(
            [r["year"] for r in informs_scraper_en._sort_results(rows, "date")],
            ["2023", "2021", "2020"])
        self.assertEqual(
            [r["year"] for r in informs_scraper_en._sort_results(rows, "date-asc")],
            ["2020", "2021", "2023"])
        src = (SCRIPTS_DIR / "informs_scraper_en.py").read_text(encoding="utf-8")
        self.assertIn('params["sortBy"] = "Most_Recent"', src)
        self.assertIn('params["sortBy"] = "Earliest_First"', src)

    def test_cdp_sort_results_and_reject(self):
        import cdp_scraper
        rows = [{"year": "2020"}, {"year": "2022"}, {"year": ""}, {"year": "2021"}]
        self.assertEqual(
            [r["year"] for r in cdp_scraper._sort_cdp_results(rows, "date")],
            ["2022", "2021", "2020", ""])
        self.assertEqual(
            [r["year"] for r in cdp_scraper._sort_cdp_results(rows, "date-asc")],
            ["2020", "2021", "2022", ""])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cdp_scraper.cdp_search("test", 1, sort_by="date-asc"), [])

