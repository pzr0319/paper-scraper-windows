# paper-scraper Agent Skill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `paper-scraper-windows` 仓库包装成面向本地交互式 AI 工具的 Agent Skill（根目录 `SKILL.md` + 自检 `doctor.py` + 安装引导 `setup_env.py` + 排错文档 + README 更新），不修改现有抓取逻辑。

**Architecture:** 仓库根目录即 Skill 目录；`SKILL.md` 规定 AI 在对话中逐项询问使用者、把回答映射为非交互命令行参数调用现有脚本，并读取脚本结尾成果总结汇报。`doctor.py` 纯标准库只读检查环境（依赖、脚本、Chrome、网络、Cookie 数量），`setup_env.py` 复用 doctor 结果引导安装依赖。

**Tech Stack:** Python 3.8+（`doctor.py` / `setup_env.py` 仅用标准库；测试用 `unittest`）；Markdown（`SKILL.md`、`references/troubleshooting.md`、README）。

**Spec:** `docs/superpowers/specs/2026-12-25-paper-scraper-skill-design.md`

## Global Constraints

- 仅支持本地、有交互的 AI 工具（如 Claude Code）；不支持 Claude 网页端/手机端（SKILL.md description 必须写明）。
- AI 必须在对话中询问使用者（登录状态、Cookie 来源、网络、搜索条件、下载优先级、格式、下载位置、输出文件名），不得静默采用默认值。
- `doctor.py` 只读：不安装依赖、不启动 Chrome、不输出 Cookie 值；输出只用 ASCII 标记 `[OK]` / `[MISSING]` / `[WARN]` / `[INFO]`。
- `setup_env.py` 必须征得同意（交互输入 `y` 或 `--yes`）后才能执行 pip；`--dry-run` 绝不调用 subprocess；安装命令必须用 `sys.executable -m pip`。
- 不修改现有抓取脚本（`sd_scraper*.py`、`cdp_scraper.py`、`cdp_search.py`、`extract_cookies_cdp.py`、`informs_scraper*.py`）。
- 所有脚本需可从任意 cwd 以绝对路径调用（skill_dir = 脚本自身所在目录）。
- 提交在功能分支 `feat/agent-skill` 上进行（`main` 为默认分支）。

## Review Focus

- 非本地/无交互环境：SKILL.md 必须明确拒绝并说明不支持网页端/手机端（Task 3 测试检查 description 含「网页端」及「不适用」类表述；Task 3 测试检查「仅本地交互」相关关键词）。
- Windows 路径含空格/中文：SKILL.md 与 README 中的命令必须用双引号包裹 `<skill_dir>` 路径（Task 3 测试检查 `"<skill_dir>/` 形式的引用）。
- `doctor.py` 在目录缺失/依赖缺失/无 Chrome/无网络时不崩溃且 `ok=False`（Task 1 测试 `test_run_checks_missing_base_dir_not_ok`、`test_check_scripts_missing_dir`）。
- `setup_env.py` 使用者拒绝确认时绝不执行 pip，`--dry-run` 绝不执行 subprocess（Task 2 测试 `test_confirm_no_skips_install`、`test_dry_run_prints_without_installing`）。
- Windows 终端编码：输出避免 emoji，测试子进程使用 `PYTHONIOENCODING=utf-8` 读取（Task 1 `test_doctor_json_output`）。

---

### Task 0: 创建功能分支

- [ ] **Step 1: 创建并切换到功能分支**

Run:
```bash
cd /c/paper-scraper && git checkout -b feat/agent-skill
```
Expected: `Switched to a new branch 'feat/agent-skill'`

---

### Task 1: `doctor.py` 环境自检

**Files:**
- Create: `doctor.py`
- Create: `tests/__init__.py`（空文件）
- Create: `tests/test_skill_tools.py`

**Interfaces:**
- Consumes: `cdp_scraper._detect_network_mode(verbose=False) -> (proxy, label, vpn_adapter)`（仅 `check_network()` 内延迟导入）
- Produces:
  - `check_python() -> tuple[bool, str]`
  - `check_modules() -> list[dict]`，每项 `{"name": str, "required": bool, "purpose": str, "ok": bool}`
  - `check_scripts(base_dir: str | None = None) -> list[dict]`，每项 `{"name": str, "ok": bool}`
  - `check_chrome() -> tuple[bool, str]`
  - `check_cookies() -> dict`，键 `available: bool`, `sciencedirect: int`, `informs: int`, `error: str`
  - `check_network() -> dict`，键 `proxy`, `label`, `vpn_adapter`
  - `run_checks(base_dir=None, check_network=True, check_cookies=True) -> dict`，键：
    `ok: bool`, `python: {"ok": bool, "version": str}`, `modules: list`, `scripts: list`,
    `chrome: {"ok": bool, "path": str}`, `network: dict | None`, `cookies: dict | None`,
    `missing_required: list[str]`, `missing_optional: list[str]`
  - `format_report(result: dict) -> str`
  - `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Write the failing tests**

在 `tests/test_skill_tools.py` 写入（`tests/__init__.py` 留空）：

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestDoctor -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'doctor'`

- [ ] **Step 3: Implement `doctor.py`**

实现要点（纯标准库，顶层只 import stdlib）：

- `BASE_DIR = os.path.dirname(os.path.abspath(__file__))`
- `SCRIPTS = ("sd_scraper.py", "sd_scraper_en.py", "cdp_scraper.py", "cdp_search.py", "extract_cookies_cdp.py", "informs_scraper.py", "informs_scraper_en.py")`
- `MODULES = (("curl_cffi", True, "TLS 指纹搜索/PDF 直连（必需）"), ("browser_cookie3", True, "从 Chrome 磁盘读取 Cookie（必需）"), ("openpyxl", False, "xlsx 导出"), ("websocket", False, "DevTools PDF 下载"), ("playwright", False, "Chrome 策略A/主方法 PDF 下载"), ("bs4", False, "INFORMS 页面解析"), ("lxml", False, "INFORMS HTML 解析后端"))`
- 模块检测用 `importlib.util.find_spec(name) is not None`（`bs4` 的 import 名就是 `bs4`）
- `check_chrome()` 候选路径：
  - Windows: `os.environ.get("CHROME_BIN")`、`C:/Program Files/Google/Chrome/Application/chrome.exe`、`C:/Program Files (x86)/Google/Chrome/Application/chrome.exe`、`os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")`
  - macOS: `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`、`os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")`
  - 其他: `shutil.which("google-chrome")` / `"google-chrome-stable"` / `"chromium"` / `"chromium-browser"`
  - 返回 `(True, found_path)` 或 `(False, "")`
- `check_cookies()`：若 `browser_cookie3` 不可用返回 `{"available": False, "sciencedirect": 0, "informs": 0, "error": "browser_cookie3 未安装"}`；否则对 `".sciencedirect.com"` 与 `".pubsonline.informs.org"` 分别调用 `browser_cookie3.chrome(domain_name=domain)` 并计数；异常捕获写入 `error` 字符串，返回 `available: True`（即使计数 0）
- `check_network()`：`sys.path.insert(0, BASE_DIR)` 后 `import cdp_scraper`，调用 `_detect_network_mode(verbose=False)`；`label` 为 None 时设为 `"未检测到 VPN/代理接口"`；异常时返回 `{"proxy": None, "label": "检测失败: <err>", "vpn_adapter": None}`
- `run_checks(base_dir=None, check_network=True, check_cookies=True)`：
  - `base_dir = base_dir or BASE_DIR`
  - `python_ok, py_ver = check_python()`（`sys.version_info >= (3, 8)`，版本串 `f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"`）
  - `missing_required = [m["name"] for m in modules if m["required"] and not m["ok"]]`
  - `missing_optional = [m["name"] for m in modules if not m["required"] and not m["ok"]]`
  - `scripts_ok = all(...)`；`chrome_ok, _ = check_chrome()`
  - `ok = python_ok and not missing_required and scripts_ok`（Chrome 缺失只作为 `[WARN]`，不算 `ok=False`？**否**：Chrome 是下载必需，测试 `test_run_checks_missing_base_dir_not_ok` 只依赖 scripts 失败，要求 `ok = python_ok and not missing_required and scripts_ok and chrome_ok`；本机 Chrome 存在不影响测试）
  - 只有 `check_network=True` 才写入 `network`，否则 `None`；`check_cookies=True` 才写入 `cookies`，否则 `None`
- `format_report(result)`：首行 `"Paper Scraper 环境自检"`；逐项打印 `[OK] Python {version}` / `[MISSING] 依赖 {name}（必需：{purpose}）` / `[WARN] 可选依赖 {name} 未安装（{purpose}）` / `[MISSING] 脚本 {name}` / `[OK] Chrome: {path}` / `[MISSING] 未找到 Chrome` / `[INFO] 网络：{label}` / `[INFO] Chrome Cookie：ScienceDirect {n} 个 / INFORMS {n} 个`；结尾 `"结论：环境可用"`（ok）或 `"结论：缺少必需项，请先运行 python setup_env.py"`（not ok）
- `main(argv=None)`：argparse 参数 `--json`（`json.dumps(result, ensure_ascii=False, indent=2)`）、`--skip-network`、`--skip-cookies`；非 JSON 打印 `format_report(result)`；返回 `0 if result["ok"] else 1`

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestDoctor -v`
Expected: PASS (5 tests)

再手动验证：`python doctor.py --skip-network --skip-cookies`（应显示 `[OK]` 行与结论）

- [ ] **Step 5: Commit**

```bash
cd /c/paper-scraper
git add doctor.py tests/__init__.py tests/test_skill_tools.py
git commit -m "feat(skill): add doctor.py environment self-check with tests"
```

---

### Task 2: `setup_env.py` 安装引导

**Files:**
- Create: `setup_env.py`
- Modify: `tests/test_skill_tools.py`（追加 `TestSetupEnv`）

**Interfaces:**
- Consumes: `doctor.run_checks(check_network=False, check_cookies=False) -> dict`、`doctor.format_report(result) -> str`（Task 1）
- Produces:
  - `build_install_commands(check_result: dict, include_playwright: bool = True, req_path: str | None = None) -> list[list[str]]`
  - `main(argv: list[str] | None = None) -> int`
  - 常量 `BASE_DIR`、`REQ_PATH = os.path.join(BASE_DIR, "requirements.txt")`

- [ ] **Step 1: Write the failing tests**

在 `tests/test_skill_tools.py` 顶部补充 `from unittest import mock`，并追加：

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestSetupEnv -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'setup_env'`

- [ ] **Step 3: Implement `setup_env.py`**

实现要点：

- 顶部把脚本目录插入 `sys.path` 后 `import doctor`（保证任意 cwd 可运行）
- `BASE_DIR = os.path.dirname(os.path.abspath(__file__))`；`REQ_PATH = os.path.join(BASE_DIR, "requirements.txt")`
- `build_install_commands(check_result, include_playwright=True, req_path=None)`：
  - `missing_any = bool(check_result.get("missing_required")) or bool(check_result.get("missing_optional"))`
  - 若 `missing_any` 追加 `[sys.executable, "-m", "pip", "install", "-r", req_path or REQ_PATH]`
  - 若 `include_playwright and "playwright" in check_result.get("missing_optional", [])` 追加 `[sys.executable, "-m", "pip", "install", "playwright"]`
  - 返回列表（可能为空）
- `main(argv=None)`：
  - argparse：`--dry-run`（只打印将执行的命令）、`--yes`（跳过确认）、`--no-playwright`
  - `res = doctor.run_checks(check_network=False, check_cookies=False)`
  - `cmds = build_install_commands(res, include_playwright=not args.no_playwright)`
  - 若 `not cmds`：打印 `"依赖已齐全，无需安装。"`；返回 `0 if res.get("ok") else 1`
  - 打印 `"将执行以下命令："` 逐条 `print("  " + " ".join(cmd))`
  - `if args.dry_run: return 0`
  - 非 `--yes`：`input("是否继续安装？[Y/n]: ")`（EOFError 视为 `"n"`）；小写后为 `"n"`/`"no"` → 打印 `"已取消。"` 返回 1
  - 逐条 `r = subprocess.run(cmd)`；`r.returncode != 0` → 打印失败命令并返回该退出码
  - 安装完成后打印 `"安装完成，重新检查环境…"`，`res2 = doctor.run_checks(check_network=False, check_cookies=False)`，打印 `doctor.format_report(res2)`，返回 `0 if res2.get("ok") else 1`
  - 结尾提示：`"提示：Playwright 只需 pip install playwright，无需 playwright install chromium（脚本连接已启动的 Chrome 调试端口）。"`

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestSetupEnv -v`
Expected: PASS (5 tests)

再手动验证：`python setup_env.py --dry-run`（不实际安装）

- [ ] **Step 5: Commit**

```bash
cd /c/paper-scraper
git add setup_env.py tests/test_skill_tools.py
git commit -m "feat(skill): add setup_env.py dependency installer with tests"
```

---

### Task 3: `SKILL.md` 与 `references/troubleshooting.md`

**Files:**
- Create: `SKILL.md`
- Create: `references/troubleshooting.md`
- Modify: `tests/test_skill_tools.py`（追加 `TestSkillDocs`）

**Interfaces:**
- Consumes: `doctor.py`、`setup_env.py`、现有脚本 CLI 参数（`--browser-cookies`、`--cookies`、`--proxy`、`--network`、`--priority`、`--format`、`--output`、`--filename`、`--download-pdfs`、`--chrome-login`、`--cookies-file`、`--download-pdf`、`-o`）
- Produces: Skill 文档

- [ ] **Step 1: Write the failing tests**

追加：

```python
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
                    '"<skill_dir>/'):
            self.assertIn(ref, text)

    def test_troubleshooting_exists(self):
        p = REPO_ROOT / "references" / "troubleshooting.md"
        self.assertTrue(p.exists())
        text = p.read_text(encoding="utf-8")
        for kw in ("403", "Cloudflare", "browser_cookie3", "Playwright", "doctor.py", "setup_env.py"):
            self.assertIn(kw, text)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestSkillDocs -v`
Expected: FAIL (`FileNotFoundError` for `SKILL.md`)

- [ ] **Step 3: Write `SKILL.md`**

必须包含：

1. YAML frontmatter：
   ```yaml
   ---
   name: paper-scraper
   description: 使用机构账号在 ScienceDirect 或 INFORMS PubsOnLine 搜索文献、批量下载 PDF 并导出信息表格（CSV/XLSX/JSON）。仅适用于能执行本地命令的本地交互式 AI 工具（如 Claude Code）；不适用于 Claude 网页端/手机端等无法访问本机 Chrome 的环境。当用户要求按关键词/作者/期刊/ISSN 查找论文、下载 PDF 全文、导出文献清单或批量抓取期刊论文时使用。
   ---
   ```
2. **定位与前提**：仅本地交互式 AI 工具；Windows/macOS/Linux；本机 Chrome 已登录机构账号；绝不索取账号密码；不绕过付费墙；遵守限速；不适用于网页端/手机端。
3. **路径约定**：`<skill_dir>` = SKILL.md 所在目录；所有命令用 `python "<skill_dir>/xxx.py"`（双引号包裹，便于 Windows 空格/中文路径）。
4. **步骤 0：环境自检**：运行 `python "<skill_dir>/doctor.py"`；缺必需依赖 → 说明缺失并征得同意后运行 `python "<skill_dir>/setup_env.py"`（非交互加 `--yes`）；Chrome 未找到/Cookie 为 0 → 按 `references/troubleshooting.md` 引导登录。
5. **步骤 1：在对话中询问使用者**（表格：询问项 / 默认建议 / 说明），至少包含 9 项：平台、登录状态、Cookie 来源、网络、搜索条件、下载优先级（默认推荐 PDF 优先失败回退信息表格）、信息表格格式（默认 xlsx）、下载位置（默认当前启动目录）、输出文件名（默认时间戳）。明确写：**必须先问、不得静默使用默认值；用户已经说过的不要重复问**。
6. **步骤 2：执行命令**（不使用 `--interactive`，把每项回答转成参数）：
   - 参数映射表：Cookie 来源 → `--browser-cookies` / `--cookies "<path>"` / `--open-browser-login` / 游客不传；网络 → `--proxy http://...` / `--network vpn` / `--network direct`；优先级 → `--priority pdf|table|pdf-only`；格式 → `--format xlsx|csv|json|all`；位置 → `--output "<dir>"`；文件名 → `--filename "<name>"`；搜索条件 → `-m/-q/-j/-a/--issn/-n/--sort/--date/--type/--open-access`
   - ScienceDirect 命令示例（keyword/journal/author/advanced，含引号路径）
   - INFORMS 参数映射与示例：`python "<skill_dir>/informs_scraper.py" -m keyword -q "..." -n 10 --browser-cookies --download-pdf --format csv -o "<dir>"`；`--chrome-login` / `--cookies-file`；INFORMS 无 `--proxy`/`--priority`/`--filename`（用 `--download-pdf` 控制是否下载 PDF，不加则仅信息表格；自动命名 `informs_{mode}_{timestamp}`）
7. **步骤 3：汇报结果**：识别结尾 `完成！成果类型：` 或 `Done! Outcome:`；明确告知拿到 PDF（篇数 + 目录）还是仅信息表格；失败原因翻译（HTTP 403 登录过期/无权限、Cloudflare 风控、无下载按钮等）与下一步建议；可用 `ls`/`Get-ChildItem` 确认文件存在。
8. **排错**：指向 `references/troubleshooting.md`。
9. **示例对话**：一段完整的中文示例（用户请求 → AI 询问 → 执行 → 汇报）。

- [ ] **Step 4: Write `references/troubleshooting.md`**

包含小节与关键词（满足测试）：安装与自检（`doctor.py`、`setup_env.py`）、找不到 Chrome、未登录机构账号（登录步骤）、Cookie 读取为空（`browser_cookie3`）、401/403 登录过期/无权限、Cloudflare 风控/人机验证、VPN/代理如何选择（`--proxy` / `--network`）、只拿到信息表格没有 PDF 怎么办、输出目录与文件名、Windows 终端乱码/编码（`set PYTHONIOENCODING=utf-8`）、Playwright 只需 `pip install playwright`、常见错误信息对照表、仅本地交互式工具（不支持网页端/手机端）。

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestSkillDocs -v`
Expected: PASS (2 tests)

- [ ] **Step 6: Commit**

```bash
cd /c/paper-scraper
git add SKILL.md references/troubleshooting.md tests/test_skill_tools.py
git commit -m "feat(skill): add SKILL.md, troubleshooting guide and doc tests"
```

---

### Task 4: README 更新

**Files:**
- Modify: `README_zh.md`（新增「作为 Claude Skill 使用」章节，放在「快速上手」之前或「安装」之后）
- Modify: `README.md`（新增「Using as a Claude Skill」章节）
- Modify: `tests/test_skill_tools.py`（追加 `TestReadmeSkillSection`）

**Interfaces:**
- Consumes: Task 3 的 `SKILL.md`、`doctor.py`、`setup_env.py`
- Produces: README 文档

- [ ] **Step 1: Write the failing tests**

追加：

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestReadmeSkillSection -v`
Expected: FAIL (`AssertionError: '作为 Claude Skill 使用' not found`)

- [ ] **Step 3: Update README_zh.md / README.md**

中文新增：

```markdown
## 作为 Claude Skill 使用

本仓库根目录的 `SKILL.md` 可直接作为 Agent Skill 使用 —— **仅适用于本地、可交互、能执行本地命令的 AI 工具（如 Claude Code）**；**不支持 Claude 网页端 / 手机端**（云端沙盒无法访问本机 Chrome 登录态与本地文件）。

安装：

```bash
git clone https://github.com/pzr0319/paper-scraper-windows ~/.claude/skills/paper-scraper
```

（Windows 也可手动复制文件夹到 `%USERPROFILE%\.claude\skills\paper-scraper`。）

示例对话：
- "帮我找 10 篇关于 machine learning 的 ScienceDirect 论文，下载 PDF 到桌面"
- "把 INFORMS 上 supply chain 的论文导出成 CSV"

首次使用 AI 会先运行 `doctor.py` 自检环境（缺依赖时征得同意后运行 `setup_env.py`），再在对话中逐项询问登录状态、网络、搜索条件、下载优先级、信息表格格式、下载位置和输出文件名。
```

英文新增：

```markdown
## Using as a Claude Skill

The `SKILL.md` at the repository root makes this repo directly usable as an Agent Skill — **only for local, interactive AI tools that can run local commands (e.g. Claude Code)**; **Claude web / mobile apps are not supported** (their sandbox cannot access your local Chrome login state or local files).

Install:

```bash
git clone https://github.com/pzr0319/paper-scraper-windows ~/.claude/skills/paper-scraper
```

(On Windows you can also copy the folder to `%USERPROFILE%\.claude\skills\paper-scraper`.)

Example prompts:
- "Find 10 ScienceDirect papers about machine learning and download the PDFs to my Desktop"
- "Export INFORMS papers about supply chain to CSV"

On first use the AI runs `doctor.py` to check the environment (and `setup_env.py` after your consent if dependencies are missing), then asks you in chat about login status, network, search criteria, download priority, info-table format, download location and output filename.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools.TestReadmeSkillSection -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
cd /c/paper-scraper
git add README.md README_zh.md tests/test_skill_tools.py
git commit -m "docs: document Agent Skill installation and usage in READMEs"
```

---

### Task 5: 端到端静态验证

**Files:** 无新增（仅验证）

- [ ] **Step 1: 运行全部测试**

Run: `cd /c/paper-scraper && python -m unittest tests.test_skill_tools -v`
Expected: 全部 PASS

- [ ] **Step 2: 验证任意 cwd 下调用**

Run:
```bash
cd /c/Users/Asus && python /c/paper-scraper/doctor.py --skip-network --skip-cookies
cd /c/Users/Asus && python /c/paper-scraper/doctor.py --json --skip-network --skip-cookies
cd /c/Users/Asus && python /c/paper-scraper/setup_env.py --dry-run
cd /c/Users/Asus && python /c/paper-scraper/sd_scraper.py --help >/dev/null && echo HELP_OK
```
Expected: doctor 输出结论行且退出码 0（本机依赖齐全时）；JSON 可解析；`--dry-run` 不执行安装且退出码 0；`HELP_OK`

- [ ] **Step 3: 模拟安装目录**

Run:
```bash
rm -rf /tmp/skills-sim && mkdir -p /tmp/skills-sim
cp -r /c/paper-scraper /tmp/skills-sim/paper-scraper
cd /tmp && python /tmp/skills-sim/paper-scraper/doctor.py --json --skip-network --skip-cookies
```
Expected: JSON 中所有 scripts `ok=true`；无报错

- [ ] **Step 4: 查看 git 状态并确认干净**

Run: `cd /c/paper-scraper && git status --short && git log --oneline -6`
Expected: 工作区干净（设计文档/计划可随后一并提交，由执行者决定）；提交历史包含 Task 1–4

---

## 自检记录（写计划时完成）

- Spec 覆盖：SKILL.md（Task 3）、doctor.py（Task 1）、setup_env.py（Task 2）、troubleshooting.md（Task 3）、README 更新（Task 4）、验证（Task 5）——均有对应任务
- 类型一致：`run_checks` 返回键在 Task 1 定义，Task 2 仅读 `missing_required` / `missing_optional` / `ok`
- Review Focus 5 项均有测试覆盖（见各任务测试）
- 注意：`doctor.run_checks` 的 `ok` 依赖 Chrome 是否存在，测试在无 Chrome 的 CI 环境可能失败；本机（用户 Windows 已装 Chrome）通过。若需 CI 稳定可仅用 `test_run_checks_missing_base_dir_not_ok` 的脚本缺失路径
