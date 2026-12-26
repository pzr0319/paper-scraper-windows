<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper Agent Skill

> 用自然语言在本地 AI 工具（Claude Code 等）中检索 **ScienceDirect** / **INFORMS PubsOnLine** 论文、批量下载 PDF、导出信息表格的 Agent Skill。

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## 关于

本仓库包含同一项目的两种平行产物，分别放在两个顶层子目录中：

- **`scraper-cli/`（第一次上传的内容）** —— 命令行论文抓取工具。直接运行 Python 脚本，在 **ScienceDirect**（Elsevier）与 **INFORMS PubsOnLine** 上按关键词、期刊、作者、ISSN 或高级检索查找文献，可导出 CSV / XLSX / JSON 信息表格，并借助本机 Chrome 已登录的机构账号批量下载 PDF。它支持 6 种 ScienceDirect 检索模式、4 种 INFORMS 检索模式、Cookie 自动读取与 CDP 降级、VPN/代理/直连网络自适应、PDF 优先的多级下载降级链（PDF 失败时保留信息表格）以及交互式向导。适合熟悉命令行的使用者，或想把它作为脚本嵌入自己工作流的人。
- **`agent-skill/`（第二次做成的 Agent Skill）** —— 在 scraper-cli 之上增加的 Agent Skill 层（即本目录）。它让本地、可交互的 AI 工具（如 Claude Code）用自然语言驱动上述脚本：先运行 `doctor.py` 检查依赖 / 脚本 / Chrome / Cookie / 网络，再在对话中逐项询问使用者（平台、登录状态、Cookie 来源、网络环境、搜索条件、下载优先级、表格格式、保存目录、文件名），把回答转成命令执行，最后汇报拿到 PDF 还是仅信息表格。核心抓取脚本与 `scraper-cli/scripts/` 内容相同，因此本目录自包含、可整体安装到 `~/.claude/skills/paper-scraper`；**仅支持本地可执行命令的 AI 工具，不支持 Claude 网页端 / 手机端**。
- **两者的关系**：`scraper-cli` 是抓取能力的核心实现，`agent-skill` 是同一套抓取脚本的 AI 自然语言入口；核心抓取逻辑相同，区别在于交互方式（命令行参数 vs 对话式询问）。只想直接敲命令或集成脚本 → 用 [`../scraper-cli/`](../scraper-cli/README_zh.md)；想在 Claude Code 等本地 AI 工具里用自然语言完成找论文与下载 → 用本目录 `agent-skill/`。

---

## ⚠️ 使用前提醒：人机验证必须由你本人手动完成

**每次使用前请知悉**：搜索或下载 PDF 时，ScienceDirect / INFORMS 可能会弹出 Cloudflare 人机验证（如「请稍候…」「Verify you are human」、勾选框或图片验证）。

- 脚本与 AI **不能**代替你通过验证，也**不会**自动绕过人机验证。
- 验证必须由**你本人**在弹出的 Chrome 窗口里手动完成；完成后回到终端按 Enter。
- 在 AI / 非交互环境中，脚本会暂停并等待信号文件 `%TEMP%\scraper_continue.signal`（按脚本提示创建）后才会继续，最长等待 600 秒。
- 如果验证反复出现或长时间无法通过，请先停下检查机构登录状态与学校 VPN / 代理，不要陷入验证循环反复重试。
- 脚本每次启动时也会打印这条提醒；AI 工具在每次使用前也必须先向你说明这条提醒。

---

## 作为 Claude Skill 使用

本目录是一个完整的 Agent Skill 包 —— **仅适用于本地、可交互、能执行本地命令的 AI 工具（如 Claude Code）**；**不支持 Claude 网页端 / 手机端**（云端沙盒无法访问本机 Chrome 登录态与本地文件）。

### 安装

把本目录复制到 Claude Code 的 skills 目录（安装目录需命名为 `paper-scraper`，`SKILL.md` 必须位于该目录根）：

```bash
git clone https://github.com/pzr0319/paper-scraper-windows
# Git Bash / macOS / Linux
cp -r paper-scraper-windows/agent-skill ~/.claude/skills/paper-scraper
```

Windows PowerShell：

```powershell
git clone https://github.com/pzr0319/paper-scraper-windows
Copy-Item -Recurse .\paper-scraper-windows\agent-skill "$HOME\.claude\skills\paper-scraper"
```

> 新安装的 Skill 需要重启 Claude Code 会话后才会被发现。也可以直接复制本目录到 `%USERPROFILE%\.claude\skills\paper-scraper`。

> 第一次使用或不太熟悉？对 AI 说「我是第一次使用，请一步一步引导我」，Skill 会按「新手 / 初次使用引导」耐心解释每一步（详见 `SKILL.md`）。
> 下载与使用的提示词模板见 [`PROMPT_TEMPLATE.md`](PROMPT_TEMPLATE.md)（含小白首次使用引导模板）。

### 工作流程

1. **环境自检**：AI 先运行
   ```bash
   python "<skill_dir>/scripts/doctor.py"
   ```
   检查 Python、必需/可选依赖、8 个脚本、Chrome、网络与 Cookie 数量。缺依赖时会说明并征得同意后运行 `python "<skill_dir>/scripts/setup_env.py" --yes` 安装；若 Chrome 未登录机构账号会引导先登录。
2. **安装后第一次使用也必须先问：「你想查找什么文献？」** 并按下方全部询问项逐项问清楚再搜索（不得用示例/测试关键词直接开始）。**先询问「文献查找要求」再搜索**（未得到使用者明确回答前不得执行搜索；不静默采用默认值，已说过的项不重复问）——必须确认关键词/检索主题（不得预设示例关键词）、平台、数量、排序标准等：

   | # | 询问项 | 推荐默认 |
   |---|--------|---------|
   | 1 | 平台 | ScienceDirect 或 INFORMS PubsOnLine |
   | 2 | 登录状态 | 是否已在本机 Chrome 登录机构账号 |
   | 3 | Cookie 来源 | ScienceDirect：browser_cookie3 读 Chrome 磁盘（失败走 CDP）；INFORMS：`--chrome-login` |
   | 4 | 网络环境 | 自动检测到的 VPN / 代理 |
   | 5 | 搜索条件（必问） | **关键词/检索主题（不得预设）**、模式、期刊 / 作者 / ISSN、数量、**排序标准**（相关度 `relevance` / 最新优先 `date` / 最早优先 `date-asc`）、年份、文章类型、是否仅开放获取 |
   | 6 | 下载优先级 | PDF 优先，失败回退信息表格（可选仅信息表格 / 仅 PDF） |
   | 7 | 信息表格格式 | ScienceDirect 默认 `xlsx`（可 `csv` / `json` / `all`）；INFORMS 默认 `csv` |
   | 8 | 下载位置 | 启动命令时的当前目录，可指定任意目录 |
   | 9 | 输出文件名 | 带时间戳（仅 ScienceDirect 支持 `--filename`） |

   **排序标准与不支持时的驳回：**

   | 排序标准 | `--sort` 参数 | ScienceDirect | INFORMS（仅 keyword / advanced） |
   |---|---|---|---|
   | 相关度 | `relevance` | ✅ | ✅ |
   | 最新优先（新→旧） | `date` | ✅ | ✅ |
   | 最早优先（旧→新） | `date-asc` | ❌ 接口不支持，脚本会拒绝并说明原因 | ✅ |

   脚本会按所选标准在本地再次排序；若使用者要求的排序标准或筛选条件不被平台接口支持（如 ScienceDirect 的最早优先 `date-asc`、INFORMS 的 `journal` / `toc` 模式排序），必须先驳回并告知原因，请使用者改选，不得静默替换。面向使用者必须询问；开发者自测 / 自动化测试可直接传参调用，不走对话询问。

3. **执行**：把回答转成命令行参数，调用 `scripts/` 下的抓取脚本（不使用 `--interactive`）。**每篇论文自动最多尝试 3 次**；若 3 次都失败，脚本会在 Chrome 新标签页打开该论文的 PDF 页面供使用者手动下载，并**不等待、继续处理下一篇**。每出现一篇这种情况，AI 都必须先用清楚的话告诉使用者：「第 X 篇《标题》自动下载失败，我已在 Chrome 新标签页打开它的 PDF 页面，请你手动下载并保存到 `<输出目录>/pdfs/`；我先继续处理下一篇。」全部结束后再按 `需手动下载: N` 清单集中提醒一次。
4. **汇报**：根据结尾总结行（`完成！成果类型：` / `[CSV] 已保存 →` 等）明确告知拿到 PDF 还是仅信息表格、实际文件路径与失败原因建议。
5. **网络升级**：本机 VPN / 代理无法突破网站验证循环且失败**超过 3 次**时，请使用者提供学校 / 机构 VPN 地址或保存地址的本地路径，用 `scripts/probe_vpn.py "<候选地址或路径>"` 逐个探测有效 VPN 路径（`valid=true` 的代理用 `--proxy`，TUN 用 `--network vpn`）；若所有路径全部无效，则回退到本地不使用 VPN 的原始直连（ScienceDirect 加 `--network direct`，INFORMS 清空代理环境变量后运行）。

### 支持平台与能力

- **ScienceDirect**（`scripts/sd_scraper.py` / `scripts/sd_scraper_en.py`）：6 种检索模式（keyword / journal / journal_keyword / author / issn / advanced），Cookie 磁盘读取与 CDP 降级，TLS 搜索失败自动降级 CDP 搜索（保留排序标准），4 级 PDF 降级链，信息表格在 PDF 下载之前保存，排序支持相关度 / 最新优先（最早优先会被拒绝）。
- **INFORMS PubsOnLine**（`scripts/informs_scraper.py` / `scripts/informs_scraper_en.py`）：keyword / journal / toc / advanced 模式，HTML 解析（`bs4` + `lxml`），`--chrome-login` / `--browser-cookies` / `--cookies-file`，403 时自动回退 CDP 请求，keyword / advanced 支持相关度 / 最新优先 / 最早优先排序。
- **独立 CDP 工具**：`scripts/cdp_scraper.py`、`scripts/cdp_search.py`、`scripts/extract_cookies_cdp.py`。
- **仅本地交互式工具**：不支持 Claude 网页端 / 手机端。

### 示例对话

- "帮我找 10 篇关于 machine learning 的 ScienceDirect 论文，下载 PDF 到桌面"
- "把 INFORMS 上 supply chain 的论文导出成 CSV"
- "在 Energy 期刊找 2020–2024 年关于 solar cell 的综述，PDF 优先"

---

## 目录结构

```
agent-skill/
├── SKILL.md                     # Agent Skill 入口（frontmatter + 工作流）
├── README.md / README_zh.md     # 英文 / 中文说明
├── PROMPT_TEMPLATE.md           # 下载与使用提示词模板
├── LICENSE
├── requirements.txt
├── scripts/
│   ├── doctor.py                # 环境自检（只读）
│   ├── setup_env.py             # 依赖安装引导
│   ├── sd_scraper.py / sd_scraper_en.py
│   ├── informs_scraper.py / informs_scraper_en.py
│   ├── cdp_scraper.py
│   ├── cdp_search.py
│   ├── extract_cookies_cdp.py
│   └── probe_vpn.py             # 探测学校/机构 VPN 路径（验证循环升级）
├── references/
│   └── troubleshooting.md       # 小白排错指南
├── docs/
│   ├── 如何导出机构Cookie.md
│   └── superpowers/
│       ├── specs/2026-12-25-paper-scraper-skill-design.md
│       └── plans/2026-12-25-paper-scraper-skill.md
└── tests/
    ├── __init__.py
    └── test_skill_tools.py
```

说明：`<skill_dir>` 指 `SKILL.md` 所在目录（安装后即 `~/.claude/skills/paper-scraper`）；`doctor.py` 与 `setup_env.py` 也在 `scripts/` 子目录中。

---

## 排错与设计文档

- 常见问题（依赖缺失、找不到 Chrome、Cookie 为 0、401/403、Cloudflare 风控、代理选择、只有表格没有 PDF、路径与编码等）：见 [`references/troubleshooting.md`](references/troubleshooting.md)。
- 机构 Cookie 手动导出方法：见 [`docs/如何导出机构Cookie.md`](docs/如何导出机构Cookie.md)。
- 设计文档与实施计划：见 [`docs/superpowers/specs/2026-12-25-paper-scraper-skill-design.md`](docs/superpowers/specs/2026-12-25-paper-scraper-skill-design.md) 与 [`docs/superpowers/plans/2026-12-25-paper-scraper-skill.md`](docs/superpowers/plans/2026-12-25-paper-scraper-skill.md)。

## 注意事项

- 绝不索取、记录或传递账号密码；只借用使用者本机 Chrome 已有的登录态；不绕过付费墙。
- 遵守脚本默认限速（请求间隔 2–5 秒），不得调低，不得并发刷取。
- 仅用于个人学术研究，遵守所在机构与出版商的使用条款。

---

## 相关目录：scraper-cli

不经过 AI、直接使用命令行的版本位于 [`../scraper-cli/`](../scraper-cli/README_zh.md)（第一次上传的内容，含完整 CLI 参数说明）。

---

## 致谢

本项目基于并深受 **[GAO-pooh/paper-scraper](https://github.com/GAO-pooh/paper-scraper)** 的启发——这是最初的 ScienceDirect 和 INFORMS macOS 爬虫项目。感谢他们的开创性工作，为本项目的跨平台适配、CDP 绕过 Cloudflare 以及自动降级策略奠定了基础。

---

## 开源协议

MIT
