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


class TestManualVerificationNotice(unittest.TestCase):
    def test_skill_mandates_pre_use_manual_verification_reminder(self):
        text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for kw in ("使用前必须提醒", "每次使用", "必须由你", "手动完成",
                   "人机验证", "不得省略", "验证循环"):
            self.assertIn(kw, text)

    def test_readmes_carry_manual_verification_notice(self):
        zh = (REPO_ROOT / "README_zh.md").read_text(encoding="utf-8")
        en = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for kw in ("使用前提醒", "人机验证", "你本人", "手动完成"):
            self.assertIn(kw, zh)
        for kw in ("Before You Start", "human verification", "yourself", "manually"):
            self.assertIn(kw, en)
        cli = REPO_ROOT.parent / "scraper-cli"
        if (cli / "README_zh.md").exists():
            zh_cli = (cli / "README_zh.md").read_text(encoding="utf-8")
            en_cli = (cli / "README.md").read_text(encoding="utf-8")
            for kw in ("使用前提醒", "人机验证", "你本人", "手动完成"):
                self.assertIn(kw, zh_cli)
            for kw in ("Before You Start", "human verification", "yourself", "manually"):
                self.assertIn(kw, en_cli)

    def test_troubleshooting_explains_manual_verification(self):
        text = (REPO_ROOT / "references" / "troubleshooting.md").read_text(encoding="utf-8")
        self.assertIn("人机验证必须由使用者本人手动完成", text)

    def test_scraper_scripts_print_manual_verification_notice(self):
        import cdp_scraper
        import informs_scraper
        import informs_scraper_en
        import sd_scraper
        import sd_scraper_en
        checks = [
            (sd_scraper, "人机验证"),
            (sd_scraper_en, "human verification"),
            (informs_scraper, "人机验证"),
            (informs_scraper_en, "human verification"),
            (cdp_scraper, "人机验证"),
        ]
        for mod, kw in checks:
            self.assertTrue(hasattr(mod, "_print_manual_verification_notice"), mod.__name__)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                mod._print_manual_verification_notice()
            out = buf.getvalue()
            self.assertIn(kw, out, mod.__name__)
            self.assertIn("Chrome", out, mod.__name__)

    def test_scraper_cli_scripts_in_sync(self):
        cli = REPO_ROOT.parent / "scraper-cli" / "scripts"
        if not cli.exists():
            self.skipTest("scraper-cli not present")
        for name in ("sd_scraper.py", "sd_scraper_en.py", "informs_scraper.py",
                     "informs_scraper_en.py", "cdp_scraper.py", "probe_vpn.py"):
            self.assertEqual((SCRIPTS_DIR / name).read_text(encoding="utf-8"),
                             (cli / name).read_text(encoding="utf-8"), name)


class TestVpnEscalation(unittest.TestCase):
    def test_skill_documents_vpn_escalation_after_three_failures(self):
        text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for kw in ("超过 3 次", "probe_vpn.py", "学校", "机构", "--network direct",
                   "全部无效", "原始直连"):
            self.assertIn(kw, text)

    def test_docs_mention_probe_vpn(self):
        for name in ("README_zh.md", "README.md", "references/troubleshooting.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertIn("probe_vpn.py", text, name)

    def test_classify_candidates(self):
        import probe_vpn
        self.assertEqual(probe_vpn.classify_candidate("http://127.0.0.1:7897"), "proxy")
        self.assertEqual(probe_vpn.classify_candidate("socks5://10.0.0.2:1080"), "proxy")
        self.assertEqual(probe_vpn.classify_candidate("proxy.school.edu.cn:8080"), "proxy")
        self.assertEqual(
            probe_vpn.classify_candidate("https://lib-scau-edu-cn-s.vpn.scau.edu.cn/"),
            "webvpn")
        self.assertEqual(probe_vpn.classify_candidate("tun"), "tun")

    def test_extract_candidates_from_file_and_dir(self):
        import probe_vpn
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "vpn.txt"
            p.write_text(
                "# school vpn\nproxy=http://proxy.school.edu.cn:8080\n"
                "https://lib.vpn.school.edu.cn/\nremote vpn.school.edu.cn 1194\n",
                encoding="utf-8")
            got = probe_vpn.extract_candidates_from_path(str(p))
            self.assertIn("http://proxy.school.edu.cn:8080", got)
            self.assertIn("https://lib.vpn.school.edu.cn/", got)
            self.assertIn("vpn.school.edu.cn:1194", got)
            got_dir = probe_vpn.extract_candidates([d])
            self.assertIn("http://proxy.school.edu.cn:8080", got_dir)

    def test_probe_proxy_success_challenge_and_error(self):
        import probe_vpn

        class Resp:
            def __init__(self, status, text="", headers=None):
                self.status_code = status
                self.text = text
                self.headers = headers or {}

        ok = probe_vpn.probe_proxy(
            "127.0.0.1:7897",
            fetcher=lambda *a, **k: Resp(200, "<html>ScienceDirect</html>"))
        self.assertTrue(ok["valid"])
        self.assertIn("--proxy http://127.0.0.1:7897", ok["suggestion"])

        blocked = probe_vpn.probe_proxy(
            "http://127.0.0.1:7897",
            fetcher=lambda *a, **k: Resp(403, "Just a moment... challenge-platform"))
        self.assertFalse(blocked["valid"])
        self.assertEqual(blocked["status"], "blocked")

        def boom(*a, **k):
            raise OSError("refused")

        down = probe_vpn.probe_proxy("http://127.0.0.1:7897", fetcher=boom)
        self.assertFalse(down["valid"])
        self.assertEqual(down["status"], "unreachable")

    def test_probe_vpn_portal_login_and_report(self):
        import probe_vpn

        class Resp:
            def __init__(self, status, text="", url=""):
                self.status_code = status
                self.text = text
                self.headers = {}
                self.url = url

        def portal_fetcher(url, proxy=None, timeout=15):
            return Resp(200, "<title>Loading...</title>",
                        "https://vpn.school.edu.cn/portal/shortcut.html")

        res = probe_vpn.probe_vpn_portal(
            "https://lib-scau-edu-cn-s.vpn.scau.edu.cn/", fetcher=portal_fetcher)
        self.assertTrue(res["reachable"])
        self.assertFalse(res["valid"])
        self.assertEqual(res["status"], "portal_login")
        report = probe_vpn.format_report([res])
        self.assertIn("所有候选路径均无效", report)
        self.assertIn("--network direct", report)

    def test_probe_tun_and_candidate_dispatch(self):
        import probe_vpn
        res = probe_vpn.probe_candidate(
            "tun", tun_detector=lambda: "Wintun Userspace Tunnel")
        self.assertTrue(res["valid"])
        self.assertEqual(res["suggestion"], "--network vpn")
        res2 = probe_vpn.probe_candidate("tun", tun_detector=lambda: None)
        self.assertFalse(res2["valid"])
        self.assertEqual(res2["status"], "no_adapter")


class TestChallengeHandling(unittest.TestCase):
    class _Page:
        def __init__(self, title="", body="",
                     url="https://www.sciencedirect.com/science/article/pii/X"):
            self._title = title
            self._body = body
            self.url = url

        def title(self):
            return self._title

        def query_selector(self, sel):
            return True

        def inner_text(self, sel):
            return self._body

    def test_page_access_state_classifies_challenge_blocked_login_ok(self):
        import sd_scraper
        cls = sd_scraper.ScienceDirectScraper
        self.assertEqual(cls._page_access_state(
            self._Page("请稍候…", "Checking your browser")), "challenge")
        self.assertEqual(cls._page_access_state(
            self._Page("ScienceDirect",
                       "There was a problem providing the content you requested")), "blocked")
        self.assertEqual(cls._page_access_state(
            self._Page("Sign in", "Sign in", url="https://id.elsevier.com/login")), "login")
        self.assertEqual(cls._page_access_state(
            self._Page("Article", "Full text article")), "ok")

    def test_manual_verification_waits_and_detects_pass(self):
        import sd_scraper

        class P:
            def __init__(self):
                self.passed = False
                self.url = "https://www.sciencedirect.com/science/article/pii/X"

            def title(self):
                return "Article" if self.passed else "请稍候…"

            def query_selector(self, sel):
                return True

            def inner_text(self, sel):
                return "Full text" if self.passed else "Checking your browser"

        p = P()
        scraper = object.__new__(sd_scraper.ScienceDirectScraper)

        def fake_wait(prompt_lines, timeout_seconds=600):
            p.passed = True

        with mock.patch.object(sd_scraper, "_wait_for_user", side_effect=fake_wait) as mw, \
             mock.patch("sd_scraper.time.sleep", lambda s: None):
            state = scraper._wait_manual_verification(p, "test")
        self.assertEqual(state, "ok")
        mw.assert_called_once()

    def test_noninteractive_detection_with_devnull(self):
        code = ("import sys; sys.path.insert(0, r'%s'); import sd_scraper; "
                "print(sd_scraper._is_interactive_stdin())" % str(SCRIPTS_DIR))
        proc = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.stdout.strip().lower(), "false")

    def test_retry_manual_download_documented_and_implemented(self):
        skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("每篇论文自动最多尝试 3 次", skill)
        self.assertIn("需手动下载", skill)
        self.assertIn("每出现一篇这种情况，都必须先用清楚的话告诉使用者", skill)
        self.assertIn("继续处理下一篇", skill)
        for name in ("sd_scraper.py", "sd_scraper_en.py"):
            src = (SCRIPTS_DIR / name).read_text(encoding="utf-8")
            self.assertIn("max_attempts = 3", src, name)
            self.assertIn("_open_pdf_for_manual_download", src, name)
            self.assertIn("需手动下载", src) if name == "sd_scraper.py" else self.assertIn("Manual: {manual}", src)

    def test_informs_only_accepts_real_pdf_bytes(self):
        for name in ("informs_scraper.py", "informs_scraper_en.py"):
            src = (SCRIPTS_DIR / name).read_text(encoding="utf-8")
            self.assertIn('content[:4] == b"%PDF"', src, name)
            self.assertNotIn('content[:4] == b"%PDF" or "pdf" in ct.lower()', src, name)

    def test_fake_printtopdf_removed_from_science_direct_flows(self):
        import cdp_scraper
        src = (SCRIPTS_DIR / "cdp_scraper.py").read_text(encoding="utf-8")
        self.assertNotIn('"Page.printToPDF"', src)
        self.assertIn("_PDF_FETCH_EXPR", src)
        self.assertTrue(hasattr(cdp_scraper, "_PDF_FETCH_EXPR"))

    def test_first_use_always_asks_search_requirements(self):
        skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for kw in ("首次安装后第一次使用", "你想查找什么文献", "不得以「测试」",
                   "不得沿用测试/示例关键词"):
            self.assertIn(kw, skill)
        prompt = (REPO_ROOT / "PROMPT_TEMPLATE.md").read_text(encoding="utf-8")
        self.assertIn("你想查找什么文献", prompt)
        for name in ("sd_scraper.py", "sd_scraper_en.py",
                     "informs_scraper.py", "informs_scraper_en.py"):
            src = (SCRIPTS_DIR / name).read_text(encoding="utf-8")
            self.assertIn("_input_required", src, name)

    def test_beginner_onboarding_guidance(self):
        skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for kw in ("新手 / 初次使用引导", "分 2~3 轮", "不要静默替对方决定",
                   "执行前复述确认", "用大白话解释原因"):
            self.assertIn(kw, skill)
        prompt = (REPO_ROOT / "PROMPT_TEMPLATE.md").read_text(encoding="utf-8")
        self.assertIn("一步一步耐心引导", prompt)
        self.assertIn("小白 / 首次使用引导提示词", prompt)
        for name, mark in (("sd_scraper.py", "欢迎使用交互式向导"),
                           ("sd_scraper_en.py", "Welcome to the interactive wizard"),
                           ("informs_scraper.py", "欢迎使用交互式向导"),
                           ("informs_scraper_en.py", "Welcome to the interactive wizard")):
            self.assertIn(mark, (SCRIPTS_DIR / name).read_text(encoding="utf-8"), name)
