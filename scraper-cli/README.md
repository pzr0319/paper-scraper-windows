<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper for Windows — scraper-cli (Command-Line Scraper)

> **paper-scraper-windows** — Automated academic paper scrapers for **ScienceDirect** and **INFORMS PubsOnLine**.
> Search papers by keyword, author, or journal, and batch-download PDFs using your institutional access.
>
> Optimized for **Windows** with full cross-platform support (macOS / Linux).

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## About

This repository contains two parallel deliverables of the same project, each in its own top-level directory:

- **`scraper-cli/` (the original upload)** — the command-line paper scraper. Run Python scripts directly to search **ScienceDirect** (Elsevier) and **INFORMS PubsOnLine** by keyword, journal, author, ISSN or advanced query, export metadata tables as CSV / XLSX / JSON, and batch-download PDFs using the institutional account already signed in to your local Chrome. It provides six ScienceDirect search modes, four INFORMS search modes, cookie reading with CDP fallback, adaptive network handling (VPN / proxy / direct), a multi-level PDF-first download fallback chain (keeping the info table if PDFs fail) and an interactive wizard. Best for users comfortable with the command line or for embedding the scripts in their own workflow.
- **`agent-skill/` (the Agent Skill built later)** — an Agent Skill layer on top of scraper-cli. It lets local, interactive AI tools (such as Claude Code) drive those scripts in natural language: first run `doctor.py` to check dependencies / scripts / Chrome / cookies / network, then ask the user about platform, login status, cookie source, network, search criteria, download priority, table format, output directory and filename in chat, turn the answers into a command, and report whether PDFs or only an info table were obtained. It relies on the scraper-cli core scripts and bundles a self-contained copy installable as `~/.claude/skills/paper-scraper`; **only local AI tools that can execute local commands are supported — Claude web / mobile apps are not supported**.
- **How they relate**: `scraper-cli` is the core scraping implementation; `agent-skill` is the natural-language AI entry point for the same scraping scripts. The scraping logic is the same — the difference is the interaction (CLI flags vs conversational questions). Use `scraper-cli/` for direct commands or scripting; use [`agent-skill/`](../agent-skill/README.md) to find papers and download PDFs in natural language with a local AI tool like Claude Code.

## ⚠️ Before You Start: Human Verification Must Be Done Manually by You

**Please read before every use**: during search or PDF download, ScienceDirect / INFORMS may show a Cloudflare human verification page (e.g. "Just a moment…", "Verify you are human", a checkbox or an image challenge).

- The scripts and the AI **cannot** pass verification for you and **will not** bypass human verification automatically.
- You must complete verification **yourself** in the opened Chrome window; then press Enter in the terminal.
- In an AI / non-interactive environment the script pauses and waits for the signal file `%TEMP%\scraper_continue.signal` (create it as prompted) before continuing, up to 600 seconds.
- If verification keeps appearing or cannot be passed, stop and check your institutional login and school VPN / proxy instead of retrying in a loop.
- Every script prints this reminder at startup; when used through the Agent Skill, the AI tool must also tell you this reminder before every use.

---

## Supported Platforms

| Script | Platform | PDF Download |
|--------|----------|--------------|
| `scripts/sd_scraper.py` / `scripts/sd_scraper_en.py` | [ScienceDirect](https://www.sciencedirect.com) (Elsevier) | Chrome download (direct-first) → in-browser fetch of real PDF bytes → DevTools capture |
| `scripts/informs_scraper.py` / `scripts/informs_scraper_en.py` | [INFORMS PubsOnLine](https://pubsonline.informs.org) | Direct HTTP with session cookie |

Files ending in `_en.py` are full English-interface versions; the others are Chinese-interface versions. Logic is essentially the same (the English ScienceDirect version has no `download_pdfs` main method, so its fallback chain has one fewer step — see below).

### Standalone CDP Tools

| Script | Purpose |
|--------|---------|
| `scripts/cdp_scraper.py` | CDP search + PDF download (self-contained, recommended for mainland China users) |
| `scripts/cdp_search.py` | Lightweight CDP search only (no PDF download) |
| `scripts/extract_cookies_cdp.py` | Launch Chrome in debug mode + extract cookies via CDP |
| `scripts/probe_vpn.py` | Probe whether school/institution VPN paths are valid (used after >3 verification-loop failures) |

---

## Core Strategy Overview

| Stage | Preferred | Fallback / Next Step | Trigger |
|-------|-----------|----------------------|---------|
| **Cookie** | `browser_cookie3` reads Chrome cookies from disk | CDP real Chrome extraction (incl. session cookies) → manual cookie file / guest | `browser_cookie3` not installed or returns empty (interactive mode asks the user for the next step) |
| **Search** | `curl_cffi` TLS fingerprint emulation | CDP real Chrome window (bypasses Cloudflare JS Challenge) | Search returns 0 results |
| **PDF Download** | ① `download_pdfs_via_chrome` (Strategy A `pdf_url` direct first) | ② `download_pdfs` → ③ CDP in-browser fetch of real PDF bytes → ④ DevTools capture → info table fallback if all fail | Previous method got 0 successes or raised an exception |
| **Response Status** | Classify by HTTP status / headers / body | Distinguish Cloudflare challenge, 403/429, login page, fake PDFs | Every HTTP response and before saving a PDF |
| **Network** | Interactive ask first (auto-detect only a default suggestion); `--proxy` / `--network` explicit choice wins | Non-interactive: auto-detect VPN/proxy (preferred) → domestic direct | Every run |
| **Download Priority** | Interactive ask / `--priority` (**user priority always wins**) | Non-interactive default: PDF first with info-table fallback | Every run |
| **Info Table Format** | Interactive ask / `--format` | Non-interactive default `xlsx` | Every run |
| **Output Dir** | Interactive ask / `--output` / `-o` path (**highest priority**) | Default `os.getcwd()` (directory where Claude / command was launched) | Every run |
| **Output Filename** | Interactive ask / `--filename` | Default timestamped name | Every run |

**Key guarantee:** Under the default (PDF-first) priority, the info table is saved **before** PDF download is attempted — even if every PDF fails, you never lose the search results.

---

## Ask-First Mechanism

Every option that affects the outcome is **asked to the user first**; auto-detection results are shown only as a recommended default and never silently decide for the user. Interactive mode (including CLI in an interactive terminal) asks item by item — press Enter to accept the default. **In non-interactive environments (Claude / other AI tools / scripts), no prompt is shown; the most convenient defaults for completing the task are used automatically.**

| # | Question | Prompt / Default Suggestion |
|---|----------|----------------------------|
| 1 | **Network** | Show auto-detection as default: "use detected VPN/proxy / other VPN proxy / TUN mode / domestic direct" |
| 2 | **Login status** | "Are you logged in to your institutional account in local Chrome?" logged in auto-read / CDP extraction / cookie file / open Chrome to log in / guest |
| 3 | **Cookie source** | browser_cookie3 from disk (recommended) / CDP extraction (incl. session) / manual cookie JSON; **when reading fails, ask the next step** (CDP / file / guest / exit) instead of silently switching |
| 4 | **Search criteria** | Search mode, keywords/journal/author/ISSN, count, sort criterion (`relevance` / `date` newest first / `date-asc` oldest first), year range, article type |
| 5 | **Download priority** | Recommended: PDF first, fall back to info table; or info table only / PDF only / custom |
| 6 | **Info table format** | `xlsx` (default) / `csv` / `json` / `all` |
| 7 | **Download location** | Default suggestion = launch `cwd`; custom path can be entered (user-specified has highest priority) |
| 8 | **Output filename** | Default timestamped name; custom filename can be entered (without extension) |

- Items already explicitly specified via CLI args/answers are not asked again
- In an interactive terminal, CLI without a mode launches the full wizard; with partial args only the missing items are asked
- Non-interactive (Claude etc.): auto-tries `browser_cookie3` (CDP extraction if empty), auto-detects VPN/proxy preferred, defaults to PDF-first + `xlsx` + current directory + timestamped filename

---

## Authentication Required

**Both TLS and CDP methods require a valid institutional login.**

The scrapers do NOT bypass the paywall — they "borrow" your existing login state:

- **TLS method**: reads cookies from your Chrome profile on disk (`browser_cookie3`), then sends them with every HTTP request.
- **CDP method**: copies your default Chrome profile (login cookies, Local Storage, etc.) and launches a real Chrome window — ScienceDirect sees a normal logged-in browser.
- **CDP cookie fallback**: when `browser_cookie3` is not installed or returns empty, the script launches the debug Chrome and actually extracts cookies via CDP (including session cookies), instead of merely launching Chrome without extracting anything.

Without a valid login, you can still search and get metadata, but full-text PDFs will be blocked.

**How to log in:**
1. Open Chrome, go to https://www.sciencedirect.com
2. Click "Sign in" → "Access through your institution"
3. Search for your university, complete SSO/CARSI login
4. Verify your institution name appears in the top-right corner

---

## Installation

```bash
pip install curl_cffi websocket-client browser-cookie3 openpyxl
```

ScienceDirect Strategy A / main-method PDF downloads require Playwright (connects to the already-running Chrome debug port, no extra browser download needed):

```bash
pip install playwright
```

For INFORMS scraper, also install:

```bash
pip install beautifulsoup4 lxml
```

Full dependency list: [`requirements.txt`](requirements.txt). The commands below assume your current directory is `scraper-cli/` (scripts live in `scripts/`); when running from the repository root use `python scraper-cli/scripts/xxx.py` instead.

---

## Related directory: agent-skill

The conversational, natural-language Agent Skill version lives in [`../agent-skill/`](../agent-skill/README.md). It adds environment self-checks, step-by-step questions and outcome reporting on top of these scripts for local AI tools such as Claude Code (**Claude web / mobile apps are not supported**).

---

## Quick Start

### ScienceDirect

```bash
# Interactive wizard (recommended for first use: asks about network and download priority)
python scripts/sd_scraper_en.py

# Keyword search, save info table (PDF first, info table fallback)
python scripts/sd_scraper_en.py -m keyword -q "machine learning" -n 100 --browser-cookies

# Keyword search + download PDFs to a custom directory (--output has highest priority)
python scripts/sd_scraper_en.py -m keyword -q "patient capital" -n 10 --browser-cookies --priority pdf --output "C:/Users/YourName/Desktop"

# Info table only, no PDF download
python scripts/sd_scraper_en.py -m keyword -q "machine learning" -n 100 --browser-cookies --priority table

# PDF only, do not save info table
python scripts/sd_scraper_en.py -m keyword -q "machine learning" -n 50 --browser-cookies --priority pdf-only

# Browse a journal (most recent first)
python scripts/sd_scraper_en.py -m journal -j "Energy" -n 200 --browser-cookies --sort date

# Keyword search within a specific journal
python scripts/sd_scraper_en.py -m journal_keyword -j "Renewable Energy" -q "solar cell" -n 50 --browser-cookies

# Search by author / advanced search
python scripts/sd_scraper_en.py -m author -a "Zhang Wei" -n 30 --browser-cookies
python scripts/sd_scraper_en.py -m advanced -q "deep learning" --date 2021-2024 --type REV -n 50 --browser-cookies --priority pdf

# Specify a VPN/proxy or force domestic direct connection
python scripts/sd_scraper_en.py -m keyword -q "machine learning" --browser-cookies --proxy http://127.0.0.1:7897
python scripts/sd_scraper_en.py -m keyword -q "machine learning" --browser-cookies --network direct
```

### INFORMS PubsOnLine

```bash
# Interactive wizard
python scripts/informs_scraper_en.py

# Keyword search
python scripts/informs_scraper_en.py -m keyword -q "supply chain" -n 100 --browser-cookies

# Browse a journal / specific volume-issue TOC
python scripts/informs_scraper_en.py -m journal -j mnsc -n 200 --browser-cookies
python scripts/informs_scraper_en.py -m toc -j mnsc -v 71 -i 3 --browser-cookies

# Keyword search + download PDFs
python scripts/informs_scraper_en.py -m keyword -q "inventory" -n 50 --browser-cookies --download-pdf

# Best login method: pop up Chrome, log in manually
python scripts/informs_scraper_en.py -m keyword -q "machine learning" -n 50 --chrome-login --download-pdf
```

#### INFORMS Journal Codes

| Code | Journal |
|------|---------|
| `mnsc` | Management Science |
| `opre` | Operations Research |
| `ijoc` | INFORMS Journal on Computing |
| `mksc` | Marketing Science |
| `msom` | Manufacturing & Service Operations Management |
| `trsc` | Transportation Science |
| `isre` | Information Systems Research |
| `orsc` | Organization Science |

---

## Download Priority: PDF or Info Table

Our **recommended priority**: **PDF first; if PDF fails / no access, keep the info table (CSV/XLSX/JSON) as fallback.** The final decision belongs to the user — **the user's priority always wins.**

### Interactive Mode

```
[Download Priority]
  Our recommended priority: PDF first; if PDF fails/no access, keep the info table (CSV/XLSX/JSON) as fallback.
    1. Accept recommendation — PDF first, fall back to info table  [default]
    2. Info table only (skip PDF download)
    3. My own priority (please describe)
```

Choosing 3 accepts keywords such as "CSV only", "PDF only", "table first then PDF", and maps them to the corresponding mode.

### CLI Mode

| Option | Meaning |
|--------|---------|
| `--priority pdf` (default) / `--download-pdfs` | PDF first; keep info table on failure / no access |
| `--priority table` | Info table only; skip PDF download |
| `--priority pdf-only` | PDF only; **do not save** the info table |

### Final Outcome Type

At the end of a run, the result is summarized based on the **actual files on disk** (valid PDF: non-empty and `%PDF` header), clearly stating whether you got PDFs or only the info table:

```
============================================================
Done! Outcome: 3 PDF(s) + info table
Output directory: D:\work\keyword_ml_20261225_120000
PDF directory: D:\work\keyword_ml_20261225_120000\pdfs
Info table: D:\work\...\keyword_ml_20261225_120000.xlsx
============================================================
```

| Situation | Final output |
|-----------|--------------|
| Default + PDF success | `Outcome: N PDF(s) + info table` |
| Default + all PDFs failed | `Outcome: info table only (no PDF downloaded)` |
| Option 2 / `--priority table` | `Outcome: info table only (PDF download skipped per your priority)` |
| PDF-only (success/failure) | `Outcome: PDF only, N paper(s) (...)` / `none (PDF download failed, and info table not saved per your priority)` |

---

## Network Environment: Interactive Ask → Auto-Detect (VPN First) → Domestic Direct

### Interactive Mode (incl. CLI in an interactive terminal): Ask First

Auto-detection result is shown as the **default suggestion** for the user to confirm:

```
[Network Environment]
  Auto-detected: VPN/proxy network — via http://127.0.0.1:7897 (source: Windows system proxy)
  Please confirm the network to use:
    1. Use detected VPN/proxy http://127.0.0.1:7897 (default)
    2. Use another VPN/proxy (enter proxy URL)
    3. VPN TUN adapter mode (no proxy URL needed)
    4. Domestic direct connection
```

When nothing is detected: "VPN/proxy (enter proxy URL) / VPN TUN mode / domestic direct (default)".

### What Auto-Detection Checks (Used Directly in Non-Interactive Environments)

1. Environment variables `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY` (upper and lower case)
2. Windows registry system proxy (**checks `ProxyEnable=1` first**, parses `ProxyServer`, supports `http=...;https=...` format)
3. macOS system proxy (`scutil --proxy`, checks `HTTPEnable` / `HTTPSEnable`)
4. VPN virtual adapter (TUN mode): Windows uses PowerShell `Get-NetAdapter` to inspect Up adapters (Wintun / WireGuard / TAP-Windows / Clash / Mihomo / sing-box / Tailscale / ZeroTier, etc.); macOS / Linux checks `tun` / `tap` / `wg` interfaces

The final conclusion is printed at startup, e.g.:

```
[Network] VPN/proxy network — via http://127.0.0.1:7897 (source: Windows system proxy)
[Network] VPN virtual adapter mode — Wintun Userspace Tunnel (TUN global proxy)
[Network] Domestic direct connection — no HTTP proxy or VPN virtual adapter detected
```

### Non-Interactive Environments / Explicit Choice

- **Non-interactive (Claude / other AI tools / scripts)**: no prompt; uses VPN/proxy (detected first) → domestic direct, whichever completes the task most conveniently
- **`--proxy URL` / `--network vpn|direct`**: explicit choice has the highest priority and skips the question

### Consistent Across All Channels

- HTTP proxy (confirmed by user or auto-detected) → Chrome is launched with `--proxy-server=...`, and `curl_cffi` search session and PDF download session receive `proxy=...`
- TUN virtual adapter → system routing already goes through the VPN; no extra flags needed
- Domestic direct → no proxy parameters injected
- Priority: **explicit user choice > interactive confirmation > auto-detected VPN/proxy (non-interactive) > domestic direct**
- **Verification loop / network escalation**: when the local VPN / proxy fails more than 3 times, ask the user for the school/institution VPN address or a local path, and probe valid VPN paths with `scripts/probe_vpn.py "<candidate or path>"`; if every path is invalid, fall back to the local original direct connection without VPN (ScienceDirect `--network direct`; INFORMS with `HTTPS_PROXY` / `HTTP_PROXY` cleared)

---

## Response Status Discrimination

To avoid mistaking login pages, challenge pages, or "fake PDFs" for successful downloads, every HTTP response and every PDF save is validated (only content starting with `%PDF` is accepted as a real PDF):

| Signal | Conclusion / Message |
|--------|----------------------|
| Header `cf-mitigated: challenge` or challenge markers in body | Cloudflare challenge/bot-check page (HTML), not PDF |
| HTTP 401 / 403 | No download permission or institutional login expired |
| HTTP 429 | Rate limited |
| HTTP ≥ 400 (other) | Request failed (with specific status code) |
| Final URL redirected to login page / CARSI / IdP | Redirected to login page, not PDF |
| Body starts with `%PDF` or `Content-Type: application/pdf` | **Real PDF, success** |
| `text/html` or body starts with `<!DOCTYPE`/`<html` (incl. sign in/login/captcha) | Login/challenge page (HTML), not PDF |
| Other | Response is not PDF (prints actual Content-Type) |

- **Before the in-browser fetch**: checks the PDF tab's final `location.href`; it must land on `sciencedirectassets.com` or `.pdf`. Then raw PDF bytes are fetched inside that tab (validating the `%PDF` header). `Page.printToPDF` is no longer used — it only printed the Chrome PDF viewer UI as a one-page "fake PDF"
- **DevTools capture**: failure notes include the actual HTTP status code / URL
- **Search token fetching**: distinguishes "blocked by Cloudflare challenge" from ordinary HTTP failure / searchToken missing

---

## How PDF Download Works

### ScienceDirect

```
Chinese version sd_scraper.py:
  ① download_pdfs_via_chrome
      Strategy A: direct download via search result pdf_url (pdfft link with md5/pid → pdf.sciencedirectassets.com, curl_cffi)
      Strategy B: CDP loads article page → clicks View PDF → captures real URL → curl_cffi direct
  ② download_pdfs (main method)
      CDP loads article page → clicks View PDF → captures popup URL → curl_cffi direct
  ③ cdp_download_pdfs (pure CDP)
      Ensures logged-in debug Chrome → opens each paper's PDF tab → fetches real PDF bytes inside the tab (requires cdp_scraper.py)
  ④ download_pdfs_devtools (websocket-client)
      Captures PDF response bytes via CDP Network/Fetch events

English version sd_scraper_en.py:
  ① download_pdfs_via_chrome → ② cdp_download_pdfs → ③ download_pdfs_devtools
```

- Moves to the next step only when the previous one returns **0 successes** (or raises); already-existing valid PDFs count as successes so re-runs don't cascade through every method
- **Up to 3 automatic attempts per paper**: if all 3 fail, the script opens that paper's PDF page in a new Chrome tab for manual download and **continues with the next paper without waiting**, printing clear instructions to save it into `pdfs/`; at the end it lists `Manual: N` and the affected papers (when used through the Agent Skill, the AI must explain this to the user every time it happens)
- Debug Chrome uniformly uses `%TEMP%\chrome_dbg_profile` (prepared by `_prepare_debug_profile()` copying the default Chrome Profile's Cookies / Preferences / History / Local Storage / IndexedDB, preserving institutional login), debug port 9222

```bash
# If Chrome isn't already logged in, use this first:
python scripts/sd_scraper_en.py --open-browser-login
# Then run your actual scrape:
python scripts/sd_scraper_en.py -m keyword -q "turbine" -n 50 --browser-cookies --priority pdf
```

### Standalone CDP Tools (Recommended for mainland China)

Due to GFW DNS poisoning and Cloudflare JS Challenges, the `curl_cffi` search path is frequently blocked from mainland China. `scripts/sd_scraper.py` automatically falls back to CDP search; the standalone CDP tools are also available:

```bash
# Step 1: Launch Chrome with debug port (auto-detects proxy)
python scripts/extract_cookies_cdp.py

# Step 2: CDP search + DOM extraction (metadata always saved as CSV, default output = current directory)
python scripts/cdp_scraper.py "enterprise digital transformation" 5

# Step 3: Search + PDF download to custom directory
python scripts/cdp_scraper.py "enterprise digital transformation" 5 --download-pdfs -o "C:/Users/YourName/Desktop"

# Lightweight: search only (no PDF download)
python scripts/cdp_search.py "machine learning" 10
```

`scripts/cdp_scraper.py` features:
- Bypasses Cloudflare JS Challenge via a real Chrome window
- `_DOM_EXTRACT_JS` extracts title/author/journal/year/PII/DOI from the DOM
- PDF captured by fetching raw bytes inside the PDF tab (validates the `%PDF` header; prevents "fake PDFs")
- Auto-detects proxy (VPN/proxy preferred, registry checks `ProxyEnable`, supports TUN adapter detection)
- Defaults output to the current directory at launch (`-o` overrides)

### INFORMS

INFORMS (Atypon platform) does not enforce JS challenges on PDF endpoints — a valid session cookie is sufficient (with 401/403/429/login-page status discrimination).

```bash
# Option 1: read cookies from Chrome (must be logged in already)
python scripts/informs_scraper_en.py -m keyword -q "inventory" -n 30 --browser-cookies --download-pdf

# Option 2: pop up Chrome, log in, then auto-extract cookies (most recommended)
python scripts/informs_scraper_en.py -m keyword -q "inventory" -n 30 --chrome-login --download-pdf

# Option 3: member credentials (direct login)
python scripts/informs_scraper_en.py -m keyword -q "inventory" -n 30 --member 123456 --password MyPwd --download-pdf
```

---

## Output

**Output defaults to `os.getcwd()` — the directory where you launched Claude / another AI tool / the command.** When `--output` (or `-o` for `scripts/cdp_scraper.py` / INFORMS) is provided, **the user-specified directory has the highest priority**; both the info table and PDFs go there (PDFs under its `pdfs/` subdirectory).

Interactive mode additionally creates a timestamped subfolder:

```
<launch dir>/
└── keyword_machine_learning_20261225_120000/       ← interactive mode: timestamped subfolder
    ├── keyword_machine_learning_20261225_120000.xlsx   ← info table (default format)
    ├── keyword_machine_learning_20261225_120000.csv    ← CSV backup (--format csv/all)
    └── pdfs/
        ├── 001_Zhang_2024_Deep learning for...pdf
        ├── 002_Li_2023_Transfer learning in...pdf
        └── ...
```

CLI mode writes directly to the `--output` directory (or current directory):

```
<launch dir or --output dir>/
├── keyword_machine_learning_20261225_120000.xlsx
└── pdfs/
    └── 001_Zhang_2024_Deep learning for...pdf
```

---

## All CLI Options

### ScienceDirect (`scripts/sd_scraper_en.py` / `scripts/sd_scraper.py`)

| Option | Description |
|--------|-------------|
| `-m`, `--mode` | `keyword` / `journal` / `journal_keyword` / `author` / `issn` / `advanced` |
| `-q`, `--query` | Search keywords (supports `AND` / `OR` / `NOT`) |
| `-j`, `--journal` | Journal name |
| `-a`, `--author` | Author name |
| `--issn` | Journal ISSN |
| `-n`, `--count` | Max papers to fetch (default: 50) |
| `--date` | Year range, e.g. `2020-2024` |
| `--sort` | Sort criterion: `relevance` (default) / `date` (newest first) / `date-asc` (oldest first; not supported by the ScienceDirect API — rejected with an explanation) |
| `--type` | Article type: `FLA` / `REV` / `SCO`, etc. |
| `--open-access` | Fetch open-access articles only |
| `--browser-cookies` | Auto-read cookies from local Chrome (falls back to CDP extraction) |
| `--cookies` | Path to a cookie JSON file |
| `--format` | Output format: `xlsx` (default) / `csv` / `json` / `all` |
| `--download-pdfs` | Download PDFs (equivalent to `--priority pdf`) |
| `--priority` | Download priority: `pdf` (default, PDF first with info-table fallback) / `table` (info table only) / `pdf-only` (PDF only, no info table) |
| `--proxy` | VPN/proxy URL (e.g. `http://127.0.0.1:7897`), takes precedence over auto-detect |
| `--network` | Network mode: `vpn` / `direct` |
| `--output` | Output directory (default: current directory at launch; highest priority when specified) |
| `--filename` | Custom output filename (without extension) |
| `--open-browser-login` | Open Chrome for manual institutional login |
| `--login-only` | Open Chrome for login only, without running a search |
| `--interactive` | Launch interactive wizard |

### Standalone CDP (`scripts/cdp_scraper.py`)

| Argument | Description |
|----------|-------------|
| `query` | Search keywords (positional, default `enterprise digital transformation`) |
| `count` | Max papers to fetch (positional, default: 3) |
| `--sort` | Sort criterion: `relevance` (default) / `date` (newest first) / `date-asc` (oldest first; not supported by the ScienceDirect API, rejected) |
| `--download-pdfs` | Download PDFs after search |
| `-o`, `--output` | Output directory (default: current directory at launch) |

### INFORMS (`scripts/informs_scraper_en.py` / `scripts/informs_scraper.py`)

| Option | Description |
|--------|-------------|
| `-m`, `--mode` | `keyword` / `journal` / `toc` / `advanced` |
| `-q`, `--query` | Search keywords |
| `-j`, `--journal` | Journal code (e.g. `mnsc`) |
| `-v`, `--volume` | Volume number (toc mode) |
| `-i`, `--issue` | Issue number (toc mode) |
| `--author` | Author name (advanced mode) |
| `--date` | Year range, e.g. `2020-2024` |
| `--sort` | Sort criterion (keyword / advanced modes only): `relevance` (default) / `date` (newest first) / `date-asc` (oldest first) |
| `-n`, `--count` | Max papers (default: 100) |
| `--chrome-login` | ★ Pop up Chrome for manual login (most reliable) |
| `--browser-cookies` | Read cookies from local Chrome |
| `--cookies-file` | Load cookies from a JSON file |
| `--member` | INFORMS member ID |
| `--password` | Account password |
| `--format` | `csv` (default) / `json` / `xlsx` |
| `--download-pdf` | Download PDFs after scraping |
| `-o`, `--output-dir` | Output directory (default: current directory at launch) |

---

## Notes

- **Institutional access required** for full-text PDF download. Open-access papers can be downloaded without login. Both TLS and CDP methods depend on your existing Chrome login session.
- **In mainland China**, `curl_cffi` search/token fetching is frequently blocked by GFW + Cloudflare; `scripts/sd_scraper.py` automatically falls back to CDP search. You can also pass `--proxy` for a local proxy or use `scripts/cdp_scraper.py`.
- **Sort criteria**: relevance (`--sort relevance`), newest first (`--sort date`) and oldest first (`--sort date-asc`) are supported; scripts additionally apply a deterministic local date sort so the order matches the chosen criterion.
- **Rejected when unsupported by the API**: the ScienceDirect search API only supports relevance and newest first, so `--sort date-asc` is rejected with an explanation; INFORMS `journal` / `toc` modes do not support sorting. The scripts never silently fall back to the default order.
- **Rate limiting**: the scraper adds random delays between requests (default 2–5 s). Do not reduce these aggressively.
- **Cross-platform**: Windows, macOS, and Linux are fully supported. The scripts auto-detect the OS and select the correct Chrome path automatically.
- **Cookie expiry**: session cookies expire (typically days to weeks). Re-login if you encounter 403 errors.
- **Under the default (PDF-first) priority, the info table is saved before PDF download** — even if all PDFs fail, your search results are safe (except `--priority pdf-only`).
- Use responsibly and in accordance with your institution's and the publishers' terms of service.

---

## Acknowledgments

This project is based on and heavily inspired by **[GAO-pooh/paper-scraper](https://github.com/GAO-pooh/paper-scraper)** — the original ScienceDirect & INFORMS scraper for macOS. We are grateful for their pioneering work, which provided the foundation for the cross-platform adaptation, CDP-based Cloudflare bypass, and auto-fallback strategy implemented here.

---

## License

MIT
