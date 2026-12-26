<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper for Windows

> **paper-scraper-windows** — Automated academic paper scrapers and an Agent Skill for **ScienceDirect** and **INFORMS PubsOnLine**.
> Search papers by keyword, journal, author, ISSN or advanced query, batch-download PDFs with your institutional account, and export metadata tables (CSV / XLSX / JSON).

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## About

This repository contains two parallel deliverables of the same project, each in its own top-level directory:

- **`scraper-cli/`** — the command-line paper scraper. Run Python scripts directly to search **ScienceDirect** (Elsevier) and **INFORMS PubsOnLine** by keyword, journal, author, ISSN or advanced query, export metadata tables as CSV / XLSX / JSON, and batch-download PDFs using the institutional account already signed in to your local Chrome. It provides six ScienceDirect search modes, four INFORMS search modes, cookie reading with CDP fallback, adaptive network handling (VPN / proxy / direct), a multi-level PDF-first download fallback chain and an interactive wizard. See **[scraper-cli/README.md](scraper-cli/README.md)** (中文: **[scraper-cli/README_zh.md](scraper-cli/README_zh.md)**).

- **`agent-skill/`** — the Agent Skill layer on top of scraper-cli. It lets local, interactive AI tools (such as Claude Code) drive those scripts in natural language: first run `doctor.py` to check dependencies / scripts / Chrome / cookies / network, then ask the user about platform, login status, cookie source, network, search criteria, download priority, table format, output directory and filename in chat, turn the answers into a command, and report whether PDFs or only an info table were obtained. It is self-contained and can be installed as a whole to `~/.claude/skills/paper-scraper`. See **[agent-skill/README.md](agent-skill/README.md)** (中文: **[agent-skill/README_zh.md](agent-skill/README_zh.md)**) and the prompt templates in **[agent-skill/PROMPT_TEMPLATE.md](agent-skill/PROMPT_TEMPLATE.md)**.

**How they relate**: `scraper-cli` is the core scraping implementation; `agent-skill` is the natural-language AI entry point for the same scraping scripts. The scraping logic is the same — the difference is the interaction (CLI flags vs conversational questions). Use `scraper-cli/` for direct commands or scripting; use `agent-skill/` to find papers and download PDFs in natural language with a local AI tool like Claude Code.

**Scope**: only local AI tools that can execute local commands are supported — Claude web / mobile apps are not supported.

---

## ⚠️ Before You Start: Human Verification Must Be Done Manually by You

During search or PDF download, ScienceDirect / INFORMS may show a Cloudflare human verification page (e.g. "Just a moment…", "Verify you are human", a checkbox or an image challenge). The scripts and the AI **cannot** pass verification for you and **will not** bypass it automatically — you must complete it **yourself** in the opened Chrome window. See the detailed notice in each subdirectory's README.

---

## Quick Start

### Use the Agent Skill (Claude Code and other local AI tools)

```bash
git clone https://github.com/pzr0319/paper-scraper-windows
mkdir -p ~/.claude/skills
cp -r paper-scraper-windows/agent-skill ~/.claude/skills/paper-scraper
python ~/.claude/skills/paper-scraper/scripts/doctor.py
```

Restart the Claude Code session, then send a natural-language request (or use the templates in [`agent-skill/PROMPT_TEMPLATE.md`](agent-skill/PROMPT_TEMPLATE.md)):

```text
请使用 paper-scraper Skill 帮我找关于「你的主题」的 ScienceDirect 论文，下载 PDF 到 D:/papers。
```

### Use the command-line scrapers

```bash
pip install -r scraper-cli/requirements.txt
python scraper-cli/scripts/sd_scraper.py --help
python scraper-cli/scripts/informs_scraper.py --help
python scraper-cli/scripts/cdp_scraper.py --help
python scraper-cli/scripts/probe_vpn.py --help
```

See **[scraper-cli/README.md](scraper-cli/README.md)** for full CLI options, PDF fallback chain, network handling and troubleshooting.

---

## Repository Structure

```
paper-scraper-windows/
├── README.md / README_zh.md     # This landing page (English / 中文)
├── LICENSE
├── scraper-cli/                 # Command-line scrapers
│   ├── README.md / README_zh.md
│   ├── requirements.txt
│   ├── docs/
│   └── scripts/
└── agent-skill/                 # Agent Skill (installable to ~/.claude/skills/paper-scraper)
    ├── SKILL.md
    ├── README.md / README_zh.md
    ├── PROMPT_TEMPLATE.md
    ├── references/troubleshooting.md
    ├── docs/
    ├── tests/
    └── scripts/
```

---

## License

MIT — see [LICENSE](LICENSE).
