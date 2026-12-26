<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper Agent Skill

> An Agent Skill that lets local AI tools (e.g. Claude Code) search **ScienceDirect** / **INFORMS PubsOnLine**, batch-download PDFs and export info tables in natural language.

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## About

This repository contains two parallel deliverables of the same project, each in its own top-level directory:

- **`scraper-cli/` (the original upload)** — the command-line paper scraper. Run Python scripts directly to search **ScienceDirect** (Elsevier) and **INFORMS PubsOnLine** by keyword, journal, author, ISSN or advanced query, export metadata tables as CSV / XLSX / JSON, and batch-download PDFs using the institutional account already signed in to your local Chrome. It provides six ScienceDirect search modes, four INFORMS search modes, cookie reading with CDP fallback, adaptive network handling (VPN / proxy / direct), a multi-level PDF-first download fallback chain (keeping the info table if PDFs fail) and an interactive wizard. Best for users comfortable with the command line or for embedding the scripts in their own workflow.
- **`agent-skill/` (the Agent Skill built later)** — an Agent Skill layer on top of scraper-cli (this directory). It lets local, interactive AI tools (such as Claude Code) drive those scripts in natural language: first run `doctor.py` to check dependencies / scripts / Chrome / cookies / network, then ask the user about platform, login status, cookie source, network, search criteria, download priority, table format, output directory and filename in chat, turn the answers into a command, and report whether PDFs or only an info table were obtained. Its core scraper scripts are identical to `scraper-cli/scripts/`, so this directory is self-contained and can be installed as a whole to `~/.claude/skills/paper-scraper`; **only local AI tools that can execute local commands are supported — Claude web / mobile apps are not supported**.
- **How they relate**: `scraper-cli` is the core scraping implementation; `agent-skill` is the natural-language AI entry point for the same scraping scripts. The scraping logic is the same — the difference is the interaction (CLI flags vs conversational questions). Use [`../scraper-cli/`](../scraper-cli/README.md) for direct commands or scripting; use `agent-skill/` to find papers and download PDFs in natural language with a local AI tool like Claude Code.

---

## ⚠️ Before You Start: Human Verification Must Be Done Manually by You

**Please read before every use**: during search or PDF download, ScienceDirect / INFORMS may show a Cloudflare human verification page (e.g. "Just a moment…", "Verify you are human", a checkbox or an image challenge).

- The scripts and the AI **cannot** pass verification for you and **will not** bypass human verification automatically.
- You must complete verification **yourself** in the opened Chrome window; then press Enter in the terminal.
- In an AI / non-interactive environment the script pauses and waits for the signal file `%TEMP%\scraper_continue.signal` (create it as prompted) before continuing, up to 600 seconds.
- If verification keeps appearing or cannot be passed, stop and check your institutional login and school VPN / proxy instead of retrying in a loop.
- Every script prints this reminder at startup; the AI tool must also tell you this reminder before every use.

---

## Using as a Claude Skill

This directory is a complete Agent Skill package — **only for local, interactive AI tools that can run local commands (e.g. Claude Code)**; **Claude web / mobile apps are not supported** (their sandbox cannot access your local Chrome login state or local files).

### Installation

Copy this directory into Claude Code's skills folder (the installed folder must be named `paper-scraper`, with `SKILL.md` at its root):

```bash
git clone https://github.com/pzr0319/paper-scraper-windows
# Git Bash / macOS / Linux
cp -r paper-scraper-windows/agent-skill ~/.claude/skills/paper-scraper
```

Windows PowerShell:

```powershell
git clone https://github.com/pzr0319/paper-scraper-windows
Copy-Item -Recurse .\paper-scraper-windows\agent-skill "$HOME\.claude\skills\paper-scraper"
```

> A newly installed Skill is discovered after restarting the Claude Code session. You can also copy this directory manually to `%USERPROFILE%\.claude\skills\paper-scraper`.

> First time / not familiar? Tell the AI "this is my first time — guide me step by step"; the Skill patiently walks beginners through every step (see the beginner onboarding section in `SKILL.md`).
> Prompt templates for installing and using this Skill: [`PROMPT_TEMPLATE.md`](PROMPT_TEMPLATE.md) (Chinese, includes a beginner onboarding template).

### Workflow

1. **Environment self-check**: the AI first runs
   ```bash
   python "<skill_dir>/scripts/doctor.py"
   ```
   to check Python, required/optional dependencies, the 8 scripts, Chrome, network and cookie counts. If dependencies are missing it explains and, after your consent, runs `python "<skill_dir>/scripts/setup_env.py" --yes` to install them; if Chrome is not signed in to your institution it guides you to sign in first.
2. **First use after installation must also start by asking: "What literature are you looking for?"** and go through all questions below before searching (never start with example/test keywords). **Ask the literature search requirements first, before searching** (do not run any search until the user answers; never silently use defaults; never re-ask what has already been answered) — always confirm the keywords/topic (never preset an example keyword), platform, count, sort criterion, etc.:

   | # | Question | Suggested default |
   |---|----------|-------------------|
   | 1 | Platform | ScienceDirect or INFORMS PubsOnLine |
   | 2 | Login status | Whether local Chrome is signed in to your institutional account |
   | 3 | Cookie source | ScienceDirect: browser_cookie3 reads Chrome disk (CDP on failure); INFORMS: `--chrome-login` |
   | 4 | Network | Detected VPN / proxy |
   | 5 | Search criteria (must ask) | **Keywords/topic (never preset)**, mode, journal / author / ISSN, count, **sort criterion** (`relevance` / `date` newest first / `date-asc` oldest first), year range, article type, open-access only |
   | 6 | Download priority | PDF first, fall back to info table (or info-table-only / PDF-only) |
   | 7 | Info-table format | ScienceDirect default `xlsx` (`csv` / `json` / `all`); INFORMS default `csv` |
   | 8 | Output location | Current working directory when launched; any directory allowed |
   | 9 | Output filename | Timestamped (only ScienceDirect supports `--filename`) |

   **Sort criteria and rejection of unsupported requests:**

   | Sort criterion | `--sort` value | ScienceDirect | INFORMS (keyword / advanced only) |
   |---|---|---|---|
   | Relevance | `relevance` | ✅ | ✅ |
   | Newest first | `date` | ✅ | ✅ |
   | Oldest first | `date-asc` | ❌ not supported by the API — rejected with an explanation | ✅ |

   Scripts additionally sort results locally by date to guarantee the requested order. If a sort criterion or filter is not supported by the platform API (e.g. oldest-first on ScienceDirect, sorting in INFORMS `journal` / `toc` modes), the request must be rejected with a clear reason and the user asked to choose a supported option — never silently substitute. End users must go through the questioning flow; developer self-tests / automated tests may call the CLI directly without it.

3. **Execute**: map the answers to CLI flags and call the scraper scripts under `scripts/` (never use `--interactive`). **Each paper gets up to 3 automatic attempts**; if all 3 fail, the script opens that paper's PDF page in a new Chrome tab for the user to download manually and **continues with the next paper without waiting**. Every time this happens, the AI must clearly tell the user first, e.g.: "Paper X <title> could not be downloaded automatically — I opened its PDF page in a new Chrome tab; please download and save it to `<output>/pdfs/` yourself; I'll continue with the next paper." After everything finishes, remind the user once more with the `Manual: N` list.
4. **Report**: based on the closing summary lines (`完成！成果类型：` / `[CSV] 已保存 →` etc.), clearly tell the user whether PDFs or only an info table were obtained, the actual file paths, and advice on failure reasons.
5. **Network escalation**: if the local VPN / proxy cannot break the site's verification loop and fails **more than 3 times**, ask the user for the school/institution VPN address or a local path, and probe valid VPN paths with `scripts/probe_vpn.py "<candidate or path>"` (a `valid=true` proxy → `--proxy`; TUN → `--network vpn`). If every path is invalid, fall back to the local original direct connection without VPN (ScienceDirect `--network direct`; INFORMS with proxy environment variables cleared).

### Supported platforms and capabilities

- **ScienceDirect** (`scripts/sd_scraper.py` / `scripts/sd_scraper_en.py`): six search modes (keyword / journal / journal_keyword / author / issn / advanced), Chrome disk cookie reading with CDP fallback, automatic CDP search fallback when TLS search fails (preserving the sort criterion), a 4-level PDF fallback chain, and the info table saved before PDFs are downloaded; supports relevance and newest-first sorting (oldest-first is rejected).
- **INFORMS PubsOnLine** (`scripts/informs_scraper.py` / `scripts/informs_scraper_en.py`): keyword / journal / toc / advanced modes, HTML parsing (`bs4` + `lxml`), `--chrome-login` / `--browser-cookies` / `--cookies-file`, automatic CDP fallback on 403, and relevance / newest-first / oldest-first sorting for keyword and advanced modes.
- **Standalone CDP tools**: `scripts/cdp_scraper.py`, `scripts/cdp_search.py`, `scripts/extract_cookies_cdp.py`.
- **Local interactive tools only**: Claude web / mobile apps are not supported.

### Example prompts

- "Find 10 ScienceDirect papers about machine learning and download the PDFs to my Desktop"
- "Export INFORMS papers about supply chain to CSV"
- "In the journal Energy, find 2020–2024 reviews about solar cells — PDF first"

---

## Directory structure

```
agent-skill/
├── SKILL.md                     # Agent Skill entry (frontmatter + workflow)
├── README.md / README_zh.md     # English / Chinese documentation
├── PROMPT_TEMPLATE.md           # Prompt templates for installing and using the Skill
├── LICENSE
├── requirements.txt
├── scripts/
│   ├── doctor.py                # Environment self-check (read-only)
│   ├── setup_env.py             # Dependency installer guide
│   ├── sd_scraper.py / sd_scraper_en.py
│   ├── informs_scraper.py / informs_scraper_en.py
│   ├── cdp_scraper.py
│   ├── cdp_search.py
│   ├── extract_cookies_cdp.py
│   └── probe_vpn.py             # Probe school/institution VPN paths (verification-loop escalation)
├── references/
│   └── troubleshooting.md       # Beginner-friendly troubleshooting guide
├── docs/
│   ├── 如何导出机构Cookie.md
│   └── superpowers/
│       ├── specs/2026-12-25-paper-scraper-skill-design.md
│       └── plans/2026-12-25-paper-scraper-skill.md
└── tests/
    ├── __init__.py
    └── test_skill_tools.py
```

Note: `<skill_dir>` means the directory containing `SKILL.md` (after installation: `~/.claude/skills/paper-scraper`); `doctor.py` and `setup_env.py` also live in the `scripts/` subdirectory.

---

## Troubleshooting and design docs

- Common issues (missing dependencies, Chrome not found, zero cookies, 401/403, Cloudflare challenges, proxy choice, table-only without PDFs, paths and encoding): see [`references/troubleshooting.md`](references/troubleshooting.md).
- Manually exporting institutional cookies: see [`docs/如何导出机构Cookie.md`](docs/如何导出机构Cookie.md).
- Design document and implementation plan: see [`docs/superpowers/specs/2026-12-25-paper-scraper-skill-design.md`](docs/superpowers/specs/2026-12-25-paper-scraper-skill-design.md) and [`docs/superpowers/plans/2026-12-25-paper-scraper-skill.md`](docs/superpowers/plans/2026-12-25-paper-scraper-skill.md).

## Notes

- Never ask for, record or transmit account passwords; only borrow the login state already present in the user's local Chrome; do not bypass paywalls.
- Respect the scripts' default rate limit (2–5 seconds between requests); never lower it or scrape concurrently.
- For personal academic research only, in compliance with your institution's and publishers' terms of use.

---

## Related directory: scraper-cli

The command-line-only version (the original upload, with full CLI reference) lives in [`../scraper-cli/`](../scraper-cli/README.md).

---

## Acknowledgments

This project is based on and deeply inspired by **[GAO-pooh/paper-scraper](https://github.com/GAO-pooh/paper-scraper)** — the original ScienceDirect and INFORMS macOS scraper. Thanks for their pioneering work, which laid the foundation for the cross-platform adaptation, CDP Cloudflare bypass and automatic fallback strategies in this project.

---

## License

MIT
