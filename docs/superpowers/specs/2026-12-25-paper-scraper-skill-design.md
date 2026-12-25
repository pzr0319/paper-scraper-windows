# paper-scraper Agent Skill 设计文档

**日期：** 2026-12-25
**状态：** 已获用户确认
**范围：** 为 `paper-scraper-windows` 仓库增加 Agent Skill 层（不改现有抓取核心逻辑）

## 目标

把现有的命令行抓取工具包装成 Agent Skill（仓库根目录 `SKILL.md`），让**小白/初学者**在**本地、可交互**的 AI 工具（如 Claude Code）里用自然语言完成论文搜索、PDF 下载与信息表格导出。

## 定位与约束

- **仅支持本地、有交互的 AI 工具**（能执行本地命令、能与使用者对话确认）：
  Claude Code 桌面/终端及类似的本地 AI 代理工具。
- **不支持** Claude 网页端 / 手机端（云端沙盒无法访问本机 Chrome 登录态、本地网络与文件）。
- **必须在对话中询问使用者**：登录状态、Cookie 来源、网络（VPN/代理/国内直连）、搜索条件、下载优先级、信息表格格式、下载位置、输出文件名——不得静默替使用者使用默认值。
- 脚本的非交互参数模式只用于「把用户在对话里的回答转成命令执行」，不是无人值守自动运行。
- 不索取账号密码、不绕过付费墙、不改现有抓取脚本逻辑、遵守限速。
- 覆盖平台：ScienceDirect + INFORMS PubsOnLine。

## 选定的方案

| 决策 | 选择 |
|------|------|
| 打包形态 | 仓库根目录 `SKILL.md`（整个仓库即 Skill，单一代码源） |
| 覆盖范围 | ScienceDirect + INFORMS |
| 环境准备 | 新增只读自检脚本 `doctor.py` + 安装引导脚本 `setup_env.py` |
| 安装方式 | clone/复制仓库到 `~/.claude/skills/paper-scraper` |

## 文件结构

```
paper-scraper-windows/
├── SKILL.md                    ← 新增：Agent Skill 指令（frontmatter + 工作流）
├── doctor.py                   ← 新增：环境自检（只读，不安装、不弹窗）
├── setup_env.py                ← 新增：依赖安装引导
├── references/
│   └── troubleshooting.md      ← 新增：小白排错指南
├── tests/
│   ├── __init__.py
│   └── test_skill_tools.py     ← 新增：doctor/setup/SKILL 文档测试（unittest）
├── docs/superpowers/...        ← 设计文档与计划
├── sd_scraper.py / sd_scraper_en.py / cdp_scraper.py / informs_scraper*.py ...（不改）
└── README.md / README_zh.md    ← 增加「作为 Claude Skill 使用」章节
```

## 组件设计

### 1. `SKILL.md`

- YAML frontmatter：`name: paper-scraper`，`description` 覆盖触发词（ScienceDirect、INFORMS、论文下载、PDF、文献检索、信息表格）并注明仅限本地交互式 AI 工具、不适用于网页端/手机端。
- 工作流：
  1. **环境自检**：运行 `python "<skill目录>/doctor.py"`；缺必需依赖 → 说明并征得同意后运行 `python "<skill目录>/setup_env.py"`；Chrome 未安装/未登录 → 引导登录。
  2. **对话中询问使用者**（9 项：平台、登录状态、Cookie 来源、网络、搜索条件、下载优先级、信息表格格式、下载位置、输出文件名），已说过的内容不重复问，不静默采用默认值。
  3. **执行**：非交互命令，把回答映射为命令行参数（ScienceDirect 使用 `--browser-cookies`/`--cookies`/`--proxy`/`--network`/`--priority`/`--format`/`--output`/`--filename` 等；INFORMS 使用 `--browser-cookies`/`--cookies-file`/`--chrome-login`/`--download-pdf`/`--format`/`-o`）。
  4. **汇报**：读取结尾成果总结（`完成！成果类型：` / `Done! Outcome:`），明确告知拿到 PDF 还是仅信息表格、失败原因（403 登录过期、Cloudflare 风控等）与下一步建议。
- 排错指向 `references/troubleshooting.md`；附完整示例对话。

### 2. `doctor.py`

- 纯标准库；ASCII 标记 `[OK]` / `[MISSING]` / `[WARN]` / `[INFO]`（避免 Windows GBK 编码问题）；退出码：必需项齐全 0，否则 1。
- 函数接口：
  - `check_python() -> tuple[bool, str]`（≥3.8）
  - `check_modules() -> list[dict]`：必需 `curl_cffi`、`browser_cookie3`；可选 `openpyxl`、`websocket`、`playwright`、`bs4`、`lxml`
  - `check_scripts(base_dir) -> list[dict]`：7 个核心脚本存在性
  - `check_chrome() -> tuple[bool, str]`：Windows/macOS/Linux 路径探测
  - `check_cookies() -> dict`：browser_cookie3 可用时仅统计 `.sciencedirect.com` / `.pubsonline.informs.org` cookie 数量（不输出值、不启动 Chrome）
  - `check_network() -> dict`：复用 `cdp_scraper._detect_network_mode`
  - `run_checks(base_dir=None, check_network=True, check_cookies=True) -> dict`
  - `format_report(result) -> str`
  - `main(argv=None) -> int`；CLI：`--json`、`--skip-network`、`--skip-cookies`
- 只读，不安装任何东西、不启动 Chrome。

### 3. `setup_env.py`

- 复用 `doctor.run_checks(check_network=False, check_cookies=False)` 获取缺失项。
- `build_install_commands(check_result, include_playwright=True, req_path=None) -> list[list[str]]`：
  - 有缺失依赖 → `[sys.executable, "-m", "pip", "install", "-r", "<skill目录>/requirements.txt"]`
  - `playwright` 缺失且允许 → `[sys.executable, "-m", "pip", "install", "playwright"]`
- CLI：`--dry-run`（只打印命令不执行）、`--yes`（跳过确认）、`--no-playwright`。
- 交互确认默认 Y，拒绝/EOF 则取消且不执行 pip；安装后重跑 doctor 并打印报告。
- 提醒：Playwright 只需 `pip install playwright`（连接已有 Chrome 调试端口，无需 `playwright install chromium`）。

### 4. `references/troubleshooting.md`

依赖安装、找不到 Chrome、未登录机构账号、Cookie 为空、401/403、Cloudflare 风控、VPN/代理选择、只有表格没有 PDF、输出目录/文件名、Windows 终端乱码/编码、常见错误对照表。

### 5. README 更新

中英文 README 各增加「作为 Claude Skill 使用 / Using as a Claude Skill」章节：适用范围（仅本地交互式 AI 工具，不支持网页/手机端）、安装命令（`git clone ... ~/.claude/skills/paper-scraper`）、示例对话、首次自检与询问说明。

## 非目标

- 不存密码、不绕过付费墙
- 不改现有抓取逻辑
- 不支持 Claude 网页端/手机端
- 不保证所有 AI 工具自动发现；本地交互式且支持 Agent Skills 规范的工具可自动识别

## 验证

1. `python -m unittest tests.test_skill_tools -v` 全部通过
2. `python doctor.py`、`python doctor.py --json --skip-network --skip-cookies` 输出正确
3. `python setup_env.py --dry-run` 只打印不安装
4. 从其他目录用绝对路径调用 `doctor.py` / `sd_scraper.py --help` 可用（模拟安装到 `~/.claude/skills/paper-scraper`）
5. 真实端到端下载需机构账号，另行验证
