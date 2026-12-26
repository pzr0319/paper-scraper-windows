<div align="right">

[English](README.md) | [简体中文](README_zh.md)

</div>

# Paper Scraper for Windows — scraper-cli（命令行抓取工具）

> **paper-scraper-windows** — 针对 **ScienceDirect** 和 **INFORMS PubsOnLine** 的自动化论文爬虫。
> 支持按关键词、作者、期刊搜索，并通过机构账号批量下载 PDF。
>
> 为 **Windows** 优化，同时完整支持 macOS / Linux。

![License](https://img.shields.io/badge/License-MIT-blue)
![Python](https://img.shields.io/badge/Python-3.8+-green)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)
![ScienceDirect](https://img.shields.io/badge/ScienceDirect-supported-orange)
![INFORMS](https://img.shields.io/badge/INFORMS-supported-orange)

---

## 关于

本仓库包含同一项目的两种平行产物，分别放在两个顶层子目录中：

- **`scraper-cli/`（第一次上传的内容）** —— 命令行论文抓取工具。直接运行 Python 脚本，在 **ScienceDirect**（Elsevier）与 **INFORMS PubsOnLine** 上按关键词、期刊、作者、ISSN 或高级检索查找文献，可导出 CSV / XLSX / JSON 信息表格，并借助本机 Chrome 已登录的机构账号批量下载 PDF。它支持 6 种 ScienceDirect 检索模式、4 种 INFORMS 检索模式、Cookie 自动读取与 CDP 降级、VPN/代理/直连网络自适应、PDF 优先的多级下载降级链（PDF 失败时保留信息表格）以及交互式向导。适合熟悉命令行的使用者，或想把它作为脚本嵌入自己工作流的人。
- **`agent-skill/`（第二次做成的 Agent Skill）** —— 在 scraper-cli 之上增加的 Agent Skill 层。它让本地、可交互的 AI 工具（如 Claude Code）用自然语言驱动上述脚本：先运行 `doctor.py` 检查依赖 / 脚本 / Chrome / Cookie / 网络，再在对话中逐项询问使用者（平台、登录状态、Cookie 来源、网络环境、搜索条件、下载优先级、表格格式、保存目录、文件名），把回答转成命令执行，最后汇报拿到 PDF 还是仅信息表格。它依赖 scraper-cli 的核心抓取脚本，并自带一份副本，可单独安装到 `~/.claude/skills/paper-scraper`；**仅支持本地可执行命令的 AI 工具，不支持 Claude 网页端 / 手机端**。
- **两者的关系**：`scraper-cli` 是抓取能力的核心实现，`agent-skill` 是同一套抓取脚本的 AI 自然语言入口；核心抓取逻辑相同，区别在于交互方式（命令行参数 vs 对话式询问）。只想直接敲命令或集成脚本 → 用 `scraper-cli/`；想在 Claude Code 等本地 AI 工具里用自然语言完成找论文与下载 → 用 [`agent-skill/`](../agent-skill/README_zh.md)。

## ⚠️ 使用前提醒：人机验证必须由你本人手动完成

**每次使用前请知悉**：搜索或下载 PDF 时，ScienceDirect / INFORMS 可能会弹出 Cloudflare 人机验证（如「请稍候…」「Verify you are human」、勾选框或图片验证）。

- 脚本与 AI **不能**代替你通过验证，也**不会**自动绕过人机验证。
- 验证必须由**你本人**在弹出的 Chrome 窗口里手动完成；完成后回到终端按 Enter。
- 在 AI / 非交互环境中，脚本会暂停并等待信号文件 `%TEMP%\scraper_continue.signal`（按脚本提示创建）后才会继续，最长等待 600 秒。
- 如果验证反复出现或长时间无法通过，请先停下检查机构登录状态与学校 VPN / 代理，不要陷入验证循环反复重试。
- 脚本每次启动时也会打印这条提醒；使用 Agent Skill 时，AI 工具在每次使用前也必须先向你说明这条提醒。

---

## 支持平台

| 脚本 | 平台 | PDF 下载方式 |
|------|------|-------------|
| `scripts/sd_scraper.py` / `scripts/sd_scraper_en.py` | [ScienceDirect](https://www.sciencedirect.com)（Elsevier） | Chrome 下载（直连优先）→ 浏览器内 fetch 真实 PDF 字节 → DevTools 拦截 |
| `scripts/informs_scraper.py` / `scripts/informs_scraper_en.py` | [INFORMS PubsOnLine](https://pubsonline.informs.org) | Session Cookie 直连下载 |

`_en.py` 结尾为英文界面版，其余为中文界面版，逻辑基本相同（ScienceDirect 英文版没有 `download_pdfs` 主方法，降级链少一级，见下文）。

### 独立 CDP 工具

| 脚本 | 用途 |
|------|------|
| `scripts/cdp_scraper.py` | CDP 搜索 + PDF 下载（独立运行，中国大陆推荐） |
| `scripts/cdp_search.py` | 轻量 CDP 搜索（不下载 PDF） |
| `scripts/extract_cookies_cdp.py` | 启动 Chrome 调试模式 + 通过 CDP 提取 Cookie |
| `scripts/probe_vpn.py` | 探测学校 / 机构 VPN 路径是否有效（验证循环失败超过 3 次后使用） |

---

## 核心策略总览

| 环节 | 优先方案 | 降级 / 后续方案 | 触发条件 |
|------|---------|----------------|---------|
| **Cookie** | `browser_cookie3` 从 Chrome 磁盘读取 | CDP 真实 Chrome 提取（含 session cookie）→ 手动 Cookie 文件 / 游客 | `browser_cookie3` 未安装或读取为空（交互模式会先询问下一步） |
| **搜索** | `curl_cffi` TLS 指纹模拟 | CDP 真实 Chrome 窗口（绕过 Cloudflare JS Challenge） | 搜索返回 0 条结果 |
| **PDF 下载** | ① `download_pdfs_via_chrome`（策略 A `pdf_url` 直连优先） | ② `download_pdfs` → ③ CDP 浏览器内 fetch 真实 PDF 字节 → ④ DevTools 拦截 → 全部失败则保留信息表格 | 前一方法 0 篇成功或抛异常 |
| **响应状态辨别** | 按 HTTP 状态码 / 响应头 / 正文判定 | 区分 Cloudflare 风控、403/429、登录页、假 PDF | 每次 HTTP 响应与保存 PDF 前 |
| **网络** | 交互询问使用者（自动检测结果仅作默认建议）；`--proxy` / `--network` 显式指定最高优先 | 非交互环境：自动检测 VPN/代理（优先）→ 检测不到直接国内直连 | 每次运行 |
| **下载优先级** | 交互询问 / `--priority` 指定（**使用者优先级最高**） | 非交互默认推荐：PDF 优先，失败回退信息表格 | 每次运行 |
| **信息表格格式** | 交互询问 / `--format` 指定 | 非交互默认 `xlsx` | 每次运行 |
| **输出目录** | 交互询问 / `--output` / `-o` 指定路径（**优先级最高**） | 默认 `os.getcwd()`（启动 Claude / 命令时的目录） | 每次运行 |
| **输出文件名** | 交互询问 / `--filename` 指定 | 默认带时间戳 | 每次运行 |

**关键保障：** 在默认（PDF 优先）优先级下，信息表格在 PDF 下载**之前**就已保存——即使所有 PDF 都下载失败，搜索结果也不会丢失。

---

## 询问机制：优先询问使用者

所有会影响结果的选项都**先询问使用者**；脚本自动检测的结果只作为「推荐默认值」展示，不替使用者做决定。交互模式（含交互终端下的 CLI）逐项询问，回车即采用默认；**非交互环境（Claude 等 AI 工具 / 脚本调用）不弹问题，自动采用最方便完成任务的默认方案**。

| # | 询问项 | 问法 / 默认建议 |
|---|--------|----------------|
| 1 | **网络环境** | 先展示自动检测结果作为默认：「使用检测到的 VPN/代理 / 其它 VPN 代理 / TUN 模式 / 国内直连」 |
| 2 | **登录状态** | 「是否已在本机 Chrome 登录机构账号？」已登录自动读取 / CDP 提取 / Cookie 文件 / 先打开 Chrome 登录 / 游客 |
| 3 | **Cookie 来源** | browser_cookie3 磁盘优先（推荐）/ CDP 提取（含 session）/ 手动 Cookie JSON；**读取失败时询问下一步**（CDP / 文件 / 游客 / 退出），不静默切换 |
| 4 | **搜索条件** | 搜索模式、关键词/期刊/作者/ISSN、数量、排序标准（`relevance` 相关度 / `date` 最新优先 / `date-asc` 最早优先）、年份范围、文章类型 |
| 5 | **下载优先级** | 推荐：PDF 优先、失败回退信息表格；或仅信息表格 / 仅 PDF / 自定义 |
| 6 | **信息表格格式** | `xlsx`（默认）/ `csv` / `json` / `all` |
| 7 | **下载位置** | 默认建议 = 启动目录 `cwd`，可输入自定义路径（使用者指定优先级最高） |
| 8 | **输出文件名** | 默认带时间戳，可输入自定义文件名（不含扩展名） |

- 使用者已通过命令行参数/回答明确指定的项不再重复询问
- 交互终端下 CLI 未提供模式时会进入完整交互向导；提供了部分参数则只询问缺失项
- 非交互环境（Claude 等 AI 工具）：自动尝试 `browser_cookie3`（为空则 CDP 提取）、自动检测 VPN/代理优先、默认 PDF 优先 + `xlsx` + 当前目录 + 时间戳文件名

---

## 认证说明：需要登录有效账号

**TLS 和 CDP 两种方法都需要有效的机构账号登录。**

抓取工具不会绕过付费墙——它们"借用"你现有的登录状态：

- **TLS 方法**：从 Chrome 磁盘读取 Cookie（`browser_cookie3`），然后随每个 HTTP 请求发送。
- **CDP 方法**：复制你默认 Chrome Profile（包含登录 Cookie、Local Storage 等），启动一个真实 Chrome 窗口——ScienceDirect 看到的只是一个已登录的正常浏览器。
- **CDP Cookie 降级**：`browser_cookie3` 未安装或读取为空时，会启动调试 Chrome 并通过 CDP 真正提取 Cookie（含 session cookie），而不是只启动 Chrome 不提取。

没有有效登录，你仍然可以搜索和获取元数据，但无法下载全文 PDF。

**登录步骤：**
1. 打开 Chrome，访问 https://www.sciencedirect.com
2. 点击右上角 "Sign in" → "Access through your institution"
3. 搜索你的学校名称，完成 SSO/CARSI 统一认证
4. 确认右上角显示你的机构名称，说明登录成功

---

## 安装

```bash
pip install curl_cffi websocket-client browser-cookie3 openpyxl
```

ScienceDirect 的策略 A / 主方法 PDF 下载需要 Playwright（连接已启动的 Chrome 调试端口，无需额外下载浏览器）：

```bash
pip install playwright
```

如需使用 INFORMS 爬虫，额外安装：

```bash
pip install beautifulsoup4 lxml
```

完整依赖列表见 [`requirements.txt`](requirements.txt)。以下命令均假设当前目录为 `scraper-cli/`（脚本位于 `scripts/` 子目录）；在仓库根目录运行时请改用 `python scraper-cli/scripts/xxx.py`。

---

## 相关目录：agent-skill

对话式、自然语言驱动的 Agent Skill 版本位于 [`../agent-skill/`](../agent-skill/README_zh.md)，它在这些脚本之上增加了环境自检、逐项询问与结果汇报流程，适用于 Claude Code 等本地 AI 工具（**不支持** Claude 网页端 / 手机端）。

---

## 快速上手

### ScienceDirect

```bash
# 交互式向导（首次使用推荐：会询问网络环境与下载优先级）
python scripts/sd_scraper.py

# 关键词搜索，保存信息表格（PDF 优先，失败回退信息表格）
python scripts/sd_scraper.py -m keyword -q "machine learning" -n 100 --browser-cookies

# 关键词搜索 + 下载 PDF 到指定目录（--output 优先级最高）
python scripts/sd_scraper.py -m keyword -q "耐心资本" -n 10 --browser-cookies --priority pdf --output "C:/Users/你的用户名/Desktop"

# 只要信息表格，不下载 PDF
python scripts/sd_scraper.py -m keyword -q "machine learning" -n 100 --browser-cookies --priority table

# 只要 PDF，不保存信息表格
python scripts/sd_scraper.py -m keyword -q "machine learning" -n 50 --browser-cookies --priority pdf-only

# 浏览期刊（按时间倒序）
python scripts/sd_scraper.py -m journal -j "Energy" -n 200 --browser-cookies --sort date

# 在指定期刊内按关键词搜索
python scripts/sd_scraper.py -m journal_keyword -j "Renewable Energy" -q "solar cell" -n 50 --browser-cookies

# 按作者搜索 / 高级搜索
python scripts/sd_scraper.py -m author -a "Zhang Wei" -n 30 --browser-cookies
python scripts/sd_scraper.py -m advanced -q "deep learning" --date 2021-2024 --type REV -n 50 --browser-cookies --priority pdf

# 指定 VPN / 代理或强制国内直连
python scripts/sd_scraper.py -m keyword -q "machine learning" --browser-cookies --proxy http://127.0.0.1:7897
python scripts/sd_scraper.py -m keyword -q "machine learning" --browser-cookies --network direct
```

### INFORMS PubsOnLine

```bash
# 交互式向导
python scripts/informs_scraper.py

# 关键词搜索
python scripts/informs_scraper.py -m keyword -q "supply chain" -n 100 --browser-cookies

# 浏览期刊 / 指定卷期目录
python scripts/informs_scraper.py -m journal -j mnsc -n 200 --browser-cookies
python scripts/informs_scraper.py -m toc -j mnsc -v 71 -i 3 --browser-cookies

# 关键词搜索 + 下载 PDF
python scripts/informs_scraper.py -m keyword -q "inventory" -n 50 --browser-cookies --download-pdf

# 最推荐的登录方式：弹出 Chrome 窗口手动登录
python scripts/informs_scraper.py -m keyword -q "machine learning" -n 50 --chrome-login --download-pdf
```

#### INFORMS 期刊代码

| 代码 | 期刊名称 |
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

## 下载优先级：PDF 还是信息表格

我们的**推荐优先级**：**优先下载 PDF；若 PDF 失败/无权限，则保留信息表格（CSV/XLSX/JSON）作为降级**。但最终由使用者决定，**使用者优先级最高**。

### 交互模式

```
【下载优先级】
  我们的推荐优先级：优先下载 PDF；若 PDF 失败/无权限，则保留信息表格（CSV/XLSX/JSON）作为降级。
    1. 同意推荐 —— PDF 优先，失败回退信息表格  [默认]
    2. 仅生成信息表格（跳过 PDF 下载）
    3. 我有自己的优先级（请直接输入说明）
```

选 3 时可输入关键词，例如「仅 CSV」「仅 PDF」「先表格后 PDF」，脚本会解析为对应模式。

### CLI 模式

| 参数 | 含义 |
|------|------|
| `--priority pdf`（默认）/ `--download-pdfs` | PDF 优先；失败/无权限时保留信息表格 |
| `--priority table` | 仅生成信息表格，跳过 PDF 下载 |
| `--priority pdf-only` | 仅下载 PDF，**不保存**信息表格 |

### 结尾成果类型

运行结束时会按磁盘上的**实际文件**（有效 PDF：非空且文件头为 `%PDF`）总结本次成果，明确告知拿到的是 PDF 还是仅信息表格：

```
============================================================
完成！成果类型：PDF 3 篇 + 信息表格
输出目录：D:\work\keyword_ml_20261225_120000
PDF 目录：D:\work\keyword_ml_20261225_120000\pdfs
信息表格：D:\work\...\keyword_ml_20261225_120000.xlsx
============================================================
```

| 情况 | 结尾输出 |
|------|---------|
| 默认 + PDF 成功 | `成果类型：PDF N 篇 + 信息表格` |
| 默认 + PDF 全失败 | `成果类型：仅信息表格（未下载到 PDF）` |
| 选 2 / `--priority table` | `成果类型：仅信息表格（按您的优先级跳过 PDF 下载）` |
| 仅 PDF（成功/失败） | `成果类型：仅 PDF N 篇（按您的优先级未保存信息表格）` / `无（PDF 下载失败，且未保存信息表格）` |

---

## 网络环境：交互询问 → 自动检测（VPN 优先）→ 国内直连

### 交互模式（含交互终端下的 CLI）：先询问使用者

自动检测结果作为**默认建议**展示，由使用者确认：

```
【网络环境】
  自动检测到：VPN/代理网络 — 通过 http://127.0.0.1:7897（来源: Windows 系统代理）
  请确认使用的网络方式：
    1. 使用检测到的 VPN/代理 http://127.0.0.1:7897（默认）
    2. 使用其它 VPN/代理（输入代理地址）
    3. VPN TUN 虚拟网卡模式（无需代理地址）
    4. 国内网络直连
```

未检测到时询问：「使用 VPN/代理（输入代理地址）/ VPN TUN 模式 / 国内网络直连（默认）」。

### 自动检测内容（非交互环境直接使用）

1. 环境变量 `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY`（大小写均检测）
2. Windows 注册表系统代理（**先确认 `ProxyEnable=1`**，再解析 `ProxyServer`，兼容 `http=...;https=...` 格式）
3. macOS 系统代理（`scutil --proxy`，检查 `HTTPEnable` / `HTTPSEnable`）
4. VPN 虚拟网卡（TUN 模式）：Windows 通过 PowerShell `Get-NetAdapter` 检查状态为 Up 的网卡描述（Wintun / WireGuard / TAP-Windows / Clash / Mihomo / sing-box / Tailscale / ZeroTier 等）；macOS / Linux 检查 `tun` / `tap` / `wg` 接口

运行开始时打印最终结论，例如：

```
[网络检测] VPN/代理网络 — 通过 http://127.0.0.1:7897（来源: Windows 系统代理）
[网络检测] VPN 虚拟网卡模式 — Wintun Userspace Tunnel（TUN 全局代理）
[网络检测] 国内网络直连 — 未检测到 HTTP 代理或 VPN 虚拟网卡
```

### 非交互环境 / 显式指定

- **非交互环境（Claude 等 AI 工具 / 脚本）**：不弹问题，自动采用 VPN/代理（检测优先）→ 国内直连，选择最方便完成任务的方式
- **`--proxy URL` / `--network vpn|direct`**：显式指定优先级最高，跳过询问

### 网络方式全通道一致

- HTTP 代理（使用者确认或自动检测）→ 启动 Chrome 时追加 `--proxy-server=...`，`curl_cffi` 的搜索 session 与 PDF 下载 session 传 `proxy=...`
- TUN 虚拟网卡 → 系统路由本身已走 VPN，无需额外参数
- 国内直连 → 不注入任何代理参数
- 优先级：**使用者显式指定 > 交互询问确认 > 自动检测的 VPN/代理（非交互） > 国内直连**
- **验证循环 / 网络升级**：本机 VPN / 代理失败超过 3 次时，请使用者提供学校 / 机构 VPN 地址或保存地址的本地路径，用 `scripts/probe_vpn.py "<候选地址或路径>"` 探测有效 VPN 路径；若所有路径全部无效，则回退到本地没有 VPN 的原始直连（ScienceDirect 用 `--network direct`，INFORMS 清空 `HTTPS_PROXY` / `HTTP_PROXY`）

---

## 网页返回状态辨别

为避免把登录页、风控页或"假 PDF"当成下载成功，每次 HTTP 响应与保存 PDF 前都会做状态辨别（且只有 `%PDF` 文件头的内容才会被当作真实 PDF 保存）：

| 判定依据 | 结论 / 提示 |
|---------|-------------|
| 响应头 `cf-mitigated: challenge` 或正文含 challenge 特征 | Cloudflare 风控/人机验证页（HTML），非 PDF |
| HTTP 401 / 403 | 无下载权限或机构登录已过期 |
| HTTP 429 | 请求过于频繁，被限流 |
| HTTP ≥ 400（其他） | 请求失败（带具体状态码） |
| 最终 URL 被重定向到登录页 / CARSI / IdP | 被重定向到登录页，非 PDF |
| 文件头为 `%PDF` 或 `Content-Type: application/pdf` | **真实 PDF，成功** |
| `text/html` 或正文以 `<!DOCTYPE`/`<html` 开头（含 sign in/login/captcha） | 登录页/人机验证页（HTML），非 PDF |
| 其他 | 响应不是 PDF（打印实际 Content-Type） |

- **浏览器内 fetch 前**：检查 PDF 标签页最终 `location.href`，必须落到 `sciencedirectassets.com` 或 `.pdf`；随后在该标签页内 `fetch` 取回原始 PDF 字节（校验 `%PDF` 文件头）。不再使用 `Page.printToPDF`（它只会把 Chrome PDF 查看器界面打印成一页"假 PDF"）
- **DevTools 拦截**：失败 note 会带上实际 HTTP 状态码 / URL
- **搜索 Token 获取**：区分「Cloudflare 风控拦截」与普通 HTTP 失败 / 未找到 searchToken

---

## PDF 下载原理与降级链

### ScienceDirect

```
中文版 sd_scraper.py：
  ① download_pdfs_via_chrome
      策略A：搜索结果里的 pdf_url 直连（带 md5/pid 的 pdfft 链接 → pdf.sciencedirectassets.com，curl_cffi 直连）
      策略B：CDP 加载文章页 → 点击 View PDF → 捕获真实 URL → curl_cffi 直连
  ② download_pdfs（主方法）
      CDP 加载文章页 → 点击 View PDF → 捕获弹窗 URL → curl_cffi 直连
  ③ cdp_download_pdfs（纯 CDP）
      先确保带登录态的调试 Chrome → 逐篇打开 PDF 标签页 → 在标签页内 fetch 取回真实 PDF 字节（需 cdp_scraper.py）
  ④ download_pdfs_devtools（websocket-client）
      通过 CDP Network/Fetch 事件拦截 PDF 响应字节

英文版 sd_scraper_en.py：
  ① download_pdfs_via_chrome → ② cdp_download_pdfs → ③ download_pdfs_devtools
```

- 仅当前一级返回 **0 篇成功**（或抛异常）时才进入下一级；已存在的有效 PDF 计入成功，重跑不会空转
- **单篇最多自动尝试 3 次**：3 次都失败时，脚本会在 Chrome 新标签页打开该论文的 PDF 页面供使用者手动下载，然后**不等待、继续处理下一篇**，并在日志中明确提示使用者手动下载保存到 `pdfs/`；全部结束后再汇总 `需手动下载: N` 与论文清单（使用 Agent Skill 时，AI 必须在每次出现时都向使用者说明清楚）
- 调试 Chrome 统一使用 `%TEMP%\chrome_dbg_profile`（启动前由 `_prepare_debug_profile()` 复制默认 Chrome Profile 的 Cookies / Preferences / History / Local Storage / IndexedDB 等，保留机构登录态），调试端口 9222

```bash
# 若 Chrome 尚未登录，先运行：
python scripts/sd_scraper.py --open-browser-login
# 再执行抓取：
python scripts/sd_scraper.py -m keyword -q "turbine" -n 50 --browser-cookies --priority pdf
```

### 独立 CDP 工具（中国大陆推荐）

由于 GFW DNS 污染和 Cloudflare JS Challenge，`curl_cffi` 搜索路径在中国大陆经常被拦截。`scripts/sd_scraper.py` 会自动降级到 CDP 搜索；也可以直接使用独立 CDP 工具：

```bash
# 步骤 1：启动 Chrome 调试模式（自动检测代理）
python scripts/extract_cookies_cdp.py

# 步骤 2：CDP 搜索 + DOM 提取（元数据始终保存为 CSV，默认输出到当前目录）
python scripts/cdp_scraper.py "enterprise digital transformation" 5

# 步骤 3：搜索 + PDF 下载到指定目录
python scripts/cdp_scraper.py "enterprise digital transformation" 5 --download-pdfs -o "C:/Users/你的用户名/Desktop"

# 轻量搜索（不下载 PDF）
python scripts/cdp_search.py "machine learning" 10
```

`scripts/cdp_scraper.py` 特性：
- 通过真实 Chrome 窗口绕过 Cloudflare JS Challenge
- `_DOM_EXTRACT_JS` 从 DOM 提取标题/作者/期刊/年份/PII/DOI
- PDF 通过在 PDF 标签页内 `fetch` 原始字节捕获（校验 `%PDF` 文件头，杜绝"假 PDF"）
- 自动检测代理（VPN/代理优先，注册表校验 `ProxyEnable`，支持 TUN 网卡检测）
- 默认输出到启动命令时的当前目录（`-o` 可覆盖）

### INFORMS

INFORMS（Atypon 平台）的 PDF 端点没有 JS 验证，有效的 Session Cookie 即可直连下载（带 401/403/429/登录页状态辨别）。

```bash
# 方式一：从 Chrome 读取 Cookie（需提前在 Chrome 中登录）
python scripts/informs_scraper.py -m keyword -q "inventory" -n 30 --browser-cookies --download-pdf

# 方式二：弹出 Chrome 窗口手动登录，自动提取 Cookie（最推荐）
python scripts/informs_scraper.py -m keyword -q "inventory" -n 30 --chrome-login --download-pdf

# 方式三：会员账号直接登录
python scripts/informs_scraper.py -m keyword -q "inventory" -n 30 --member 123456 --password MyPwd --download-pdf
```

---

## 输出目录结构

**默认输出到 `os.getcwd()`——即你启动 Claude / 其他 AI 工具 / 命令时所在的目录。** 使用 `--output`（或 `scripts/cdp_scraper.py` / INFORMS 的 `-o`）指定目录时，**使用者指定优先级最高**，CSV 表格与 PDF 都落在该目录下（PDF 在其 `pdfs/` 子目录）。

交互模式会在输出目录下再建带时间戳的子目录：

```
<启动目录>/
└── keyword_machine_learning_20261225_120000/       ← 交互模式：带时间戳的子目录
    ├── keyword_machine_learning_20261225_120000.xlsx   ← 信息表格（默认格式）
    ├── keyword_machine_learning_20261225_120000.csv    ← CSV 备份（--format csv/all）
    └── pdfs/
        ├── 001_Zhang_2024_Deep learning for...pdf
        ├── 002_Li_2023_Transfer learning in...pdf
        └── ...
```

CLI 模式直接输出到 `--output` 指定目录（或当前目录）：

```
<启动目录 or --output 目录>/
├── keyword_machine_learning_20261225_120000.xlsx
└── pdfs/
    └── 001_Zhang_2024_Deep learning for...pdf
```

---

## 完整命令行参数

### ScienceDirect（`scripts/sd_scraper.py` / `scripts/sd_scraper_en.py`）

| 参数 | 说明 |
|------|------|
| `-m`, `--mode` | `keyword` / `journal` / `journal_keyword` / `author` / `issn` / `advanced` |
| `-q`, `--query` | 搜索关键词（支持 `AND` / `OR` / `NOT`） |
| `-j`, `--journal` | 期刊名称 |
| `-a`, `--author` | 作者姓名 |
| `--issn` | 期刊 ISSN |
| `-n`, `--count` | 最大抓取数量（默认 50） |
| `--date` | 年份范围，如 `2020-2024` |
| `--sort` | 排序标准：`relevance`（默认，相关度）/ `date`（最新优先，新→旧）/ `date-asc`（最早优先，旧→新；ScienceDirect 接口不支持，脚本会拒绝并告知原因） |
| `--type` | 文章类型：`FLA` / `REV` / `SCO` 等 |
| `--open-access` | 仅抓取开放获取文章 |
| `--browser-cookies` | 自动从本机 Chrome 读取 Cookie（失败时降级 CDP 提取） |
| `--cookies` | 指定 Cookie JSON 文件路径 |
| `--format` | 输出格式：`xlsx`（默认）/ `csv` / `json` / `all` |
| `--download-pdfs` | 下载 PDF（等价于 `--priority pdf`） |
| `--priority` | 下载优先级：`pdf`（默认，PDF 优先失败回退信息表格）/ `table`（仅信息表格）/ `pdf-only`（仅 PDF 不保存表格） |
| `--proxy` | VPN/代理地址（如 `http://127.0.0.1:7897`），优先级高于自动检测 |
| `--network` | 网络方式：`vpn` / `direct` |
| `--output` | 输出目录（默认：启动命令时的当前目录；指定后优先级最高） |
| `--filename` | 自定义输出文件名（不含扩展名） |
| `--open-browser-login` | 打开 Chrome 供机构登录 |
| `--login-only` | 只打开 Chrome 等待登录，不执行搜索 |
| `--interactive` | 启动交互式向导 |

### 独立 CDP 工具（`scripts/cdp_scraper.py`）

| 参数 | 说明 |
|------|------|
| `query` | 搜索关键词（位置参数，默认 `enterprise digital transformation`） |
| `count` | 最大抓取数量（位置参数，默认 3） |
| `--sort` | 排序标准：`relevance`（默认）/ `date`（最新优先）/ `date-asc`（最早优先，ScienceDirect 接口不支持，会被拒绝） |
| `--download-pdfs` | 搜索后下载 PDF |
| `-o`, `--output` | 输出目录（默认：启动命令时的当前目录） |

### INFORMS（`scripts/informs_scraper.py` / `scripts/informs_scraper_en.py`）

| 参数 | 说明 |
|------|------|
| `-m`, `--mode` | `keyword` / `journal` / `toc` / `advanced` |
| `-q`, `--query` | 搜索关键词 |
| `-j`, `--journal` | 期刊代码（如 `mnsc`） |
| `-v`, `--volume` | 卷号（toc 模式） |
| `-i`, `--issue` | 期号（toc 模式） |
| `--author` | 作者姓名（advanced 模式） |
| `--date` | 年份范围，如 `2020-2024` |
| `--sort` | 排序标准（仅 keyword / advanced 模式）：`relevance`（默认，相关度）/ `date`（最新优先）/ `date-asc`（最早优先） |
| `-n`, `--count` | 最大抓取数量（默认 100） |
| `--chrome-login` | ★ 弹出 Chrome 手动登录（最推荐） |
| `--browser-cookies` | 从本机 Chrome 读取 Cookie |
| `--cookies-file` | 指定 Cookie JSON 文件路径 |
| `--member` | INFORMS 会员号 |
| `--password` | 账号密码 |
| `--format` | `csv`（默认）/ `json` / `xlsx` |
| `--download-pdf` | 搜索后下载 PDF |
| `-o`, `--output-dir` | 输出目录（默认：启动命令时的当前目录） |

---

## 注意事项

- **需要机构订阅权限**才能下载完整 PDF。开放获取文章无需登录。TLS 和 CDP 两种方法都依赖你现有的 Chrome 登录状态。
- **在中国大陆**，`curl_cffi` 搜索/token 获取常被 GFW + Cloudflare 拦截；`scripts/sd_scraper.py` 会自动降级到 CDP 搜索，也可用 `--proxy` 指定本地代理或使用 `scripts/cdp_scraper.py`。
- **排序标准**：支持相关度（`--sort relevance`）、最新优先（`--sort date`）、最早优先（`--sort date-asc`）；脚本会在平台排序后按日期做本地确定性排序，确保顺序符合所选标准。
- **接口不支持时拒绝**：ScienceDirect 搜索接口只支持相关度与最新优先，传 `--sort date-asc` 会被拒绝并提示原因；INFORMS 的 `journal` / `toc` 模式不支持排序。不会静默改回默认排序。
- **请求限速**：脚本在每次请求之间加入随机延迟（默认 2–5 秒），请勿降低此数值。
- **跨平台支持**：Windows / macOS / Linux 均已适配，脚本自动检测操作系统选择正确的 Chrome 路径。
- **Cookie 有时效性**：Session Cookie 通常几天到几周后过期。遇到 403 错误时重新登录即可。
- **默认（PDF 优先）下信息表格在 PDF 下载之前就已保存**——即使所有 PDF 都失败，搜索结果也不会丢失（`--priority pdf-only` 除外）。
- 请遵守所在机构及各出版商的使用条款，仅用于个人学术研究。

---

## 致谢

本项目基于并深受 **[GAO-pooh/paper-scraper](https://github.com/GAO-pooh/paper-scraper)** 的启发——这是最初的 ScienceDirect 和 INFORMS macOS 爬虫项目。感谢他们的开创性工作，为本项目的跨平台适配、CDP 绕过 Cloudflare 以及自动降级策略奠定了基础。

---

## 开源协议

MIT
