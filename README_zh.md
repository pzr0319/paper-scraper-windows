<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper for Windows

> **paper-scraper-windows** — 面向 **ScienceDirect** 与 **INFORMS PubsOnLine** 的自动化论文抓取工具与 Agent Skill。
> 支持按关键词、期刊、作者、ISSN 或高级检索查找文献，借助本机 Chrome 已登录的机构账号批量下载 PDF，并导出 CSV / XLSX / JSON 信息表格。

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## 关于

本仓库包含同一项目的两种平行产物，分别放在两个顶层子目录中：

- **`scraper-cli/`** —— 命令行论文抓取工具。直接运行 Python 脚本，在 **ScienceDirect**（Elsevier）与 **INFORMS PubsOnLine** 上按关键词、期刊、作者、ISSN 或高级检索查找文献，可导出 CSV / XLSX / JSON 信息表格，并借助本机 Chrome 已登录的机构账号批量下载 PDF。它支持 6 种 ScienceDirect 检索模式、4 种 INFORMS 检索模式、Cookie 自动读取与 CDP 降级、VPN/代理/直连网络自适应、PDF 优先的多级下载降级链以及交互式向导。详见 **[scraper-cli/README_zh.md](scraper-cli/README_zh.md)**（English: **[scraper-cli/README.md](scraper-cli/README.md)**）。

- **`agent-skill/`** —— 在 scraper-cli 之上增加的 Agent Skill 层。它让本地、可交互的 AI 工具（如 Claude Code）用自然语言驱动上述脚本：先运行 `doctor.py` 检查依赖 / 脚本 / Chrome / Cookie / 网络，再在对话中逐项询问使用者（平台、登录状态、Cookie 来源、网络环境、搜索条件、下载优先级、表格格式、保存目录、文件名），把回答转成命令执行，最后汇报拿到 PDF 还是仅信息表格。本目录自包含，可整体安装到 `~/.claude/skills/paper-scraper`。详见 **[agent-skill/README_zh.md](agent-skill/README_zh.md)**（English: **[agent-skill/README.md](agent-skill/README.md)**），以及下载与使用提示词模板 **[agent-skill/PROMPT_TEMPLATE.md](agent-skill/PROMPT_TEMPLATE.md)**。

**两者的关系**：`scraper-cli` 是抓取能力的核心实现，`agent-skill` 是同一套抓取脚本的 AI 自然语言入口；核心抓取逻辑相同，区别在于交互方式（命令行参数 vs 对话式询问）。只想直接敲命令或集成脚本 → 用 `scraper-cli/`；想在 Claude Code 等本地 AI 工具里用自然语言完成找论文与下载 → 用 `agent-skill/`。

**适用范围**：仅支持本地、可执行命令的 AI 工具；**不支持 Claude 网页端 / 手机端**。

---

## ⚠️ 使用前提醒：人机验证必须由你本人手动完成

搜索或下载 PDF 时，ScienceDirect / INFORMS 可能会弹出 Cloudflare 人机验证（如「请稍候…」「Verify you are human」、勾选框或图片验证）。脚本与 AI **不能**代替你通过验证，也**不会**自动绕过——必须由**你本人**在弹出的 Chrome 窗口里手动完成。详细说明见各子目录 README。

---

## 快速上手

### 使用 Agent Skill（Claude Code 等本地 AI 工具）

```bash
git clone https://github.com/pzr0319/paper-scraper-windows
mkdir -p ~/.claude/skills
cp -r paper-scraper-windows/agent-skill ~/.claude/skills/paper-scraper
python ~/.claude/skills/paper-scraper/scripts/doctor.py
```

重启 Claude Code 会话后，直接用自然语言发起请求（或使用 [`agent-skill/PROMPT_TEMPLATE.md`](agent-skill/PROMPT_TEMPLATE.md) 中的提示词模板）：

```text
请使用 paper-scraper Skill 帮我找关于「你的主题」的 ScienceDirect 论文，下载 PDF 到 D:/papers。
```

### 使用命令行脚本

```bash
pip install -r scraper-cli/requirements.txt
python scraper-cli/scripts/sd_scraper.py --help
python scraper-cli/scripts/informs_scraper.py --help
python scraper-cli/scripts/cdp_scraper.py --help
python scraper-cli/scripts/probe_vpn.py --help
```

完整 CLI 参数、PDF 降级链、网络处理与排错见 **[scraper-cli/README_zh.md](scraper-cli/README_zh.md)**。

---

## 仓库结构

```
paper-scraper-windows/
├── README.md / README_zh.md     # 本首页（English / 中文）
├── LICENSE
├── scraper-cli/                 # 命令行抓取工具
│   ├── README.md / README_zh.md
│   ├── requirements.txt
│   ├── docs/
│   └── scripts/
└── agent-skill/                 # Agent Skill（可安装到 ~/.claude/skills/paper-scraper）
    ├── SKILL.md
    ├── README.md / README_zh.md
    ├── PROMPT_TEMPLATE.md
    ├── references/troubleshooting.md
    ├── docs/
    ├── tests/
    └── scripts/
```

---

## 开源协议

MIT — 见 [LICENSE](LICENSE)。
