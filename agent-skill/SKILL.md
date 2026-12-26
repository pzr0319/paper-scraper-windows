---
name: paper-scraper
description: 使用机构账号在 ScienceDirect 或 INFORMS PubsOnLine 搜索文献、批量下载 PDF 并导出信息表格（CSV/XLSX/JSON）。仅适用于能执行本地命令的本地交互式 AI 工具（如 Claude Code）；不适用于 Claude 网页端/手机端等无法访问本机 Chrome 的环境。当用户要求按关键词/作者/期刊/ISSN 查找论文、下载 PDF 全文、导出文献清单或批量抓取期刊论文时使用。
---

# Paper Scraper：学术论文检索与批量下载

## 定位与前提

本 Skill 让你（AI）调用本仓库的 Python 脚本，借用使用者**本机 Chrome 中已登录的机构账号**，在 ScienceDirect 与 INFORMS PubsOnLine 搜索文献、批量下载 PDF，并导出 CSV / XLSX / JSON 信息表格。

**仅适用于能执行本地命令的本地交互式 AI 工具（如 Claude Code）。**
**不适用于 Claude 网页端 / 手机端**等运行在云端沙盒的工具——它们无法访问使用者本机的 Chrome 登录状态与本地文件。若使用者正在使用网页端 / 手机端，直接说明不适用，并请其改用本地工具。

前提与边界：

- 平台：Windows / macOS（完整支持）；Linux 不推荐——两个抓取脚本自动启动 Chrome / 登录的路径按 macOS 硬编码，Linux 下无法按本文档完成登录与 CDP 流程。Python 3.8 及以上；本机已安装 Google Chrome 并登录机构账号。
- Chrome 需装在默认路径（Windows `C:/Program Files/Google/Chrome/Application/chrome.exe`，macOS `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`）；仅装在 `%LOCALAPPDATA%` 时 `doctor.py` 可能显示 OK，但脚本自动启动 Chrome 会找不到，详见 `references/troubleshooting.md` 第 2 节。
- **绝不索取、记录或传递账号密码**；只借用使用者本机 Chrome 已有的登录态。
- **不绕过付费墙**：只下载使用者机构订阅或开放获取的论文。
- 遵守脚本默认限速（请求间隔 2–5 秒），不得调低，不得并发刷取。
- 仅用于个人学术研究，遵守所在机构与出版商的使用条款。

## 使用前必须提醒：人机验证必须由使用者本人手动完成

**每次使用本 Skill 时，在你开始询问检索要求、运行 `doctor.py` 或执行任何抓取命令之前，必须先向使用者说明下面这条提醒（用中文原样或等价表达）：**

> 提醒：搜索或下载 PDF 时，ScienceDirect / INFORMS 可能会弹出 Cloudflare 人机验证（如「请稍候…」「Verify you are human」、勾选框或图片验证）。脚本和 AI **无法**代替你通过验证——验证必须由你**本人**在弹出的 Chrome 窗口里手动完成；完成验证后回到终端按 Enter（在 AI / 非交互环境中，按脚本提示创建 `%TEMP%\scraper_continue.signal` 信号文件）继续。

- **不得省略**：每次使用都要提醒（即使之前用过、上次没遇到验证、或本次只导出信息表格，也要提醒）。
- **验证出现时必须停下**：看到人机验证 / CAPTCHA / JS Challenge 页面时，明确请使用者切换到 Chrome 窗口手动完成验证；等使用者确认完成后再继续或重试。
- **禁止**：声称 AI 或脚本能自动绕过人机验证；在使用者不知情时反复重试或长时间等待（非交互环境每次等待最长 600 秒）；让流程陷入验证循环。
- 脚本每次启动时也会打印同样的提醒（`使用前提醒：搜索或下载 PDF 时...`），看到后同样要确保使用者已经理解这条提醒。

## 新手 / 初次使用引导（必须耐心、逐步进行）

面对初次使用、自称「小白 / 不太懂」或安装后第一次使用的使用者，必须把它当成一次手把手引导，**不能一次甩出一堆术语，也不能草率跳过任何一步**：

1. **先打招呼并说明边界**：用一两句通俗的话说明本 Skill 能做什么、需要准备什么（本机 Chrome 已登录机构账号、仅支持本地 AI 工具、人机验证需本人手动完成），并确认对方是否第一次使用。
2. **环境自检用大白话解释**：运行 `doctor.py` 后，用通俗语言说明结果；发现缺失依赖 / Chrome / 未登录时，解释「这是什么、为什么需要、不处理会怎样」，**征得同意后再处理**，不要直接甩一串英文报错。
3. **需要登录时给出一一步一步的操作**：例如 ScienceDirect：打开 Chrome → 访问 `www.sciencedirect.com` → 点右上角 Sign in → Access through your institution → 输入并选择学校 → 完成统一身份认证 → 回到对话告诉我；不要假设对方知道 CARSI / 机构登录是什么。
4. **逐项询问检索要求（可分 2~3 轮，不要堆成一大段）**：每个问题都用通俗语言解释并给例子或选项，例如：
   - 「你想搜什么主题或关键词？」（必填）
   - 「在哪个平台找：ScienceDirect（爱思唯尔，综合学科）还是 INFORMS（管理 / 运筹）？」
   - 「大概要几篇？排序要相关度最高（最匹配主题）还是最新发表优先？」
   - 「要下载 PDF 全文，还是只要论文信息表格？如果 PDF 下不到，回退信息表格可以吗？」
   - 「保存在哪里？默认放在当前文件夹，也可以指定如 `D:/papers`。」
   使用者说「不知道 / 你看着办」时，用一两句话给出推荐选项及理由并请对方确认（「我建议……，可以吗？」），**不要静默替对方决定**。
5. **执行前复述确认**：把整理好的平台、关键词、数量、排序、优先级、格式、目录、网络 / 登录方式用编号列表复述一次，问「按这个执行可以吗？」，确认后再运行抓取命令。
6. **执行中及时说明**：遇到人机验证、需要登录、某篇 3 次失败转手动下载、网络升级等情况，第一时间用通俗的话告诉使用者该做什么（在哪个 Chrome 窗口点什么、完成后怎么回复）。
7. **结束后耐心汇报与下一步**：列出 PDF 目录、信息表格、需手动下载清单；若失败，用大白话解释原因并给出可执行的下一步建议；询问是否需要调整关键词或继续检索。

## 验证循环网络升级：本地 VPN 超过 3 次失败 → 学校/机构 VPN → 探测 → 原始直连

当本机自带的 VPN / 代理无法突破网站的人机验证循环时，按以下顺序升级（**不要一直用同一网络方式重试**）：

1. **计数**：每使用当前网络方式执行一次搜索或 PDF 下载，只要遇到人机验证页 / Cloudflare 拦截 / JS Challenge / 搜索 0 条且被拦截 / 403 / 连续超时，就记 1 次失败。切换网络方式后失败计数重置。
2. **本地 VPN 最多试 3 次**：使用本机检测到的本地 VPN / 代理（系统代理、`127.0.0.1:7897` 等本地客户端、本机 TUN 网卡）失败**超过 3 次**（即第 4 次失败）后，停止用本地 VPN 重试，进入第 3 步。
3. **请使用者提供学校 / 机构 VPN**：明确询问使用者：
   - 学校或机构的 VPN 地址（如 WebVPN 门户 `https://xxx.vpn.xxx.edu.cn/`、机构 HTTP / SOCKS 代理 `http://host:port`、`socks5://host:port`），**或**
   - 保存 VPN 地址 / 配置的本地**路径**（文件或目录），由你去探测其中有效的 VPN 路径。
4. **探测有效 VPN 路径**：运行
   ```bash
   python "<skill_dir>/scripts/probe_vpn.py" "<候选地址或路径>" --json
   ```
   可一次传入多个候选（地址、路径或 `tun`）；脚本逐个探测并返回有效路径与建议参数：
   - `kind=proxy` 且 `valid=true` → 后续命令加 `--proxy <代理地址>`（INFORMS：设置 `HTTPS_PROXY` / `HTTP_PROXY` 环境变量）。
   - `kind=tun` 且 `valid=true` → 本机已有 VPN 虚拟网卡，后续命令加 `--network vpn`（INFORMS 直接运行）。
   - `kind=webvpn` 门户可达但需要登录 → 请使用者在 Chrome 打开该门户登录机构账号后再重试；它不是 HTTP 代理，不能直接当 `--proxy` 用。
5. **全部无效 → 回退本地原始直连（不使用 VPN）**：如果所有候选路径都探测无效，或使用者无法提供任何学校 / 机构 VPN，则改用本机没有 VPN 时最原始的直连网络进行操作：
   - ScienceDirect：命令加 `--network direct`，并确保未设置 `HTTPS_PROXY` / `HTTP_PROXY`（必要时先清空环境变量）。
   - INFORMS：清空 `HTTPS_PROXY` / `HTTP_PROXY` 环境变量后直接运行。
   - 直连仍被拦截时，如实告知使用者并保留信息表格，不要继续无限重试或陷入验证循环。

## 路径约定

- `<skill_dir>` = 本 `SKILL.md` 所在目录（抓取脚本与 `doctor.py` / `setup_env.py` 位于其下的 `scripts/` 子目录，另有 `references/`、`docs/`、`tests/`）。
- 所有命令统一写成 `python "<skill_dir>/scripts/xxx.py"`。**路径必须用双引号包裹**，以兼容 Windows 含空格 / 中文的路径。
- 命令中的中文参数、文件路径同样要用双引号包裹。

## 步骤 0：环境自检（首次使用先做）

> **首次安装后第一次使用（强制引导）**：完成环境自检后，必须立刻进入步骤 1，先问使用者「**你想查找什么文献？**」并逐项询问完整检索要求；**未完成询问前不得执行任何搜索或抓取命令**，不得替使用者预设关键词或直接套用示例/测试参数。

1. 运行环境自检：
   ```bash
   python "<skill_dir>/scripts/doctor.py"
   ```
   - 退出码为 0 且结尾显示 `结论：环境可用` → 进入步骤 1。
   - 需要结构化结果可加 `--json`；只排查依赖 / 脚本时可加 `--skip-network --skip-cookies`。
2. 若出现 `[MISSING] 依赖 ...（必需：...）`：
   - 先向使用者**说明缺少哪些必需依赖**，征得同意后再安装（非交互环境加 `--yes`）：
     ```bash
     python "<skill_dir>/scripts/setup_env.py" --yes
     ```
   - 安装完成后重新运行 `doctor.py` 确认。**未经使用者同意不得自动安装。**
3. **同时检查 `[WARN] 可选依赖 ... 未安装`**：`doctor.py` 仍会显示「环境可用」，但下列流程会失败或降级。若使用者要用到对应功能，**先说明缺少哪个可选依赖及后果**，征得同意后再运行 `python "<skill_dir>/scripts/setup_env.py" --yes`（可加 `--no-playwright` 只装其余依赖）：
   - `bs4` 或 `lxml` 缺失 + 平台为 INFORMS：`bs4` 缺失会导致解析为空 / 无结果；`lxml` 缺失会报 `FeatureNotFound` 崩溃。**INFORMS 基本必须补齐两者**。
   - `playwright` 缺失 + ScienceDirect 需要登录（`--open-browser-login` / `--login-only`；INFORMS `--chrome-login` 不使用 Playwright）或选择 PDF 优先（`--priority pdf` / `pdf-only`）：登录流程直接报错退出，PDF 策略 ①/② 被跳过。
   - `websocket` 缺失：`cdp_scraper` 无法导入，CDP 搜索降级、策略 ③ CDP PDF、策略 ④ DevTools PDF 与 `doctor.py` 网络检测均不可用。
   - `openpyxl` 缺失 + 需要 `xlsx` 输出：会回退为 CSV，提前告知使用者。
4. 若报告 `[MISSING] 未找到 Chrome`：按 `references/troubleshooting.md` 第 2 节安装 Chrome 到默认系统路径（`CHROME_BIN` 不能修复主流程的 Chrome 启动）。
5. 若 `[INFO] Chrome Cookie` 数量为 0：按 `references/troubleshooting.md` 引导使用者登录机构账号（ScienceDirect：把 `--open-browser-login` 附在完整抓取命令上，或运行 `--login-only`；INFORMS：`--chrome-login` 必须配合 `-m`/`-q` 等搜索参数）或改用其他 Cookie 来源。

## 步骤 1：在对话中询问使用者（必须）

**在开始任何搜索或执行任何抓取脚本之前，必须先完成上方「使用前必须提醒」（说明人机验证必须由使用者本人手动完成），再向使用者询问「文献查找要求」。对初次使用者按上方「新手 / 初次使用引导」耐心分步进行。** 至少确认：

1. **检索主题 / 关键词或检索式** —— 必须由使用者提供；**不得替使用者预设、沿用示例或默认关键词**（如不得默认用 "machine learning" / "digital transformation"）
2. 平台、检索模式、数量、排序标准、年份范围、文章类型、是否仅开放获取等（见下表）
3. **排序标准必须由使用者选择**（见下方「排序标准」表），并严格按所选标准传给 `--sort`

**未得到使用者对检索要求的明确回答前，不得执行搜索，也不得写入任何结果文件。** 使用者未回答的项必须继续追问，不能用默认值静默替代。**必须先问、不得静默使用默认值；用户已经说过的不要重复问。** 在对话里用中文编号列出问题，等使用者回答后再执行。表中「推荐默认」只是建议，不是替使用者做决定。

**首次安装后的第一次使用（无论使用者第一句话多模糊，例如只说「帮我下载论文」或「找几篇文献」）**：必须从「你想查找什么文献？」开始，按下方询问表逐项问清楚后再搜索；**不得**因为使用者只说了一句话就自行补齐关键词/数量/排序，也不得直接运行带示例参数的抓取命令。只有使用者自己已经在需求里明确给出的项可以不重复问，其余必须问。

### 排序标准（必须按使用者选择执行）

| 排序标准 | `--sort` 参数 | ScienceDirect | INFORMS（仅 keyword / advanced） |
|---|---|---|---|
| 相关度 | `relevance` | ✅ 支持 | ✅ 支持 |
| 最新优先（新 → 旧） | `date` | ✅ 支持 | ✅ 支持 |
| 最早优先（旧 → 新） | `date-asc` | ❌ 接口不支持 | ✅ 支持 |

- 脚本会按所选标准请求平台接口，并在本地再次按日期排序，确保结果顺序与使用者要求一致。
- **若使用者要求的排序标准或筛选条件不被平台接口支持**（例如 ScienceDirect 的最早优先 `date-asc`、ScienceDirect 在非 advanced 模式使用 `--open-access` / `--type`、INFORMS 的 journal / toc 模式排序）：**必须明确驳回并告知原因**（说明接口只支持哪些选项），请使用者改选已支持的排序标准；**不得静默替换、忽略或改回默认排序**。
- **面向任何使用者的正常使用都必须遵守以上询问流程**。只有**使用者本人明确说明「这是开发者自测 / 自动化测试，不需要询问」**时，才可直接通过命令行参数调用脚本（如 `--sort date`）。**不得以「测试」「示例」「演示」「你自己决定」或「先跑一次看看」为由跳过询问**；不得沿用测试/示例关键词（如 `machine learning`、`digital transformation`）作为默认检索词。

| # | 询问项 | 推荐默认 | 说明 |
|---|--------|---------|------|
| 1 | 平台 | ScienceDirect 或 INFORMS PubsOnLine | 决定使用哪组脚本与参数 |
| 2 | 登录状态 | — | 是否已在**本机 Chrome** 登录机构账号；未登录先引导登录 |
| 3 | Cookie 来源 | ScienceDirect：browser_cookie3 读 Chrome 磁盘；INFORMS：`--chrome-login` | 已登录自动读取；失败可 CDP 提取（需要 Playwright）、Cookie JSON 文件或先登录 Chrome。若使用者选择「游客」：INFORMS 不传 Cookie 参数；ScienceDirect 不能靠省略参数，见步骤 2 说明 |
| 4 | 网络环境 | 自动检测到的 VPN / 代理 | 先使用本机检测到的 VPN / 代理（失败超过 3 次后按「验证循环网络升级」请使用者提供学校 / 机构 VPN 地址或路径并探测，全部无效则改用 `--network direct`）；INFORMS 只认代理环境变量（`HTTPS_PROXY`/`HTTP_PROXY`）或 VPN TUN，不读系统代理 |
| 5 | 搜索条件 | — | **必须先问**：搜索模式（关键词 / 期刊 / 作者 / ISSN 等）、**关键词或检索主题（必须由使用者回答，不得预设）**、数量 `-n`（SD 默认 50，INFORMS 默认 100）、**排序标准**（相关度 `relevance` / 最新优先 `date` / 最早优先 `date-asc`；ScienceDirect 不支持 `date-asc`，需说明并请使用者改选）、年份范围、文章类型、是否仅开放获取 |
| 6 | 下载优先级 | PDF 优先，失败回退信息表格 | 可选仅信息表格或仅 PDF；ScienceDirect 用 `--priority`，INFORMS 用是否加 `--download-pdf` |
| 7 | 信息表格格式 | `xlsx`（INFORMS 默认 `csv`） | ScienceDirect：`xlsx` / `csv` / `json` / `all`；INFORMS：`csv` / `json` / `xlsx` |
| 8 | 下载位置 | 启动命令时的当前目录 | 可指定任意目录，如 `"D:/papers"`；ScienceDirect 用 `--output`，INFORMS 用 `-o` |
| 9 | 输出文件名 | 带时间戳 | 仅 ScienceDirect 支持 `--filename`；INFORMS 自动命名 `informs_{mode}_{timestamp}` |

## 步骤 2：执行命令

**不要使用 `--interactive`**（AI 工具通常是非交互环境，向导会等待输入而卡住）；INFORMS 没有 `--interactive`，但**不带任何参数运行同样会进入交互向导**。把步骤 1 的回答逐项转成参数，拼成一条命令执行。

### ScienceDirect

脚本：`sd_scraper.py`（中文界面）/ `sd_scraper_en.py`（英文界面），参数相同。

| 使用者回答 | 参数 |
|---|---|
| Cookie：Chrome 磁盘读取 | `--browser-cookies` |
| Cookie：Cookie JSON 文件 | `--cookies "<path>"` |
| Cookie：先打开 Chrome 登录 | `--open-browser-login`（附在完整抓取命令上，登录后自动提取 Cookie 并继续）；仅登录不抓取用 `--login-only` |
| Cookie：游客（不登录） | **不能省略 Cookie 参数**：传 `--cookies "<不存在的文件路径>.json"`，并同时用 `--priority table`（见下方说明） |
| 网络：本地代理 | `--proxy http://127.0.0.1:7897`（地址以使用者回答为准） |
| 网络：VPN TUN 模式 | `--network vpn` |
| 网络：国内直连 | `--network direct` |
| 优先级：PDF 优先失败回退表格 | `--priority pdf`（推荐） |
| 优先级：仅信息表格 | `--priority table` |
| 优先级：仅 PDF 不保存表格 | `--priority pdf-only` |
| （旧式写法，可不传） | `--download-pdfs`（帮助中说明等价于 `--priority pdf`；建议统一用 `--priority`） |
| 信息表格格式 | `--format xlsx` / `csv` / `json` / `all` |
| 下载位置 | `--output "<dir>"` |
| 输出文件名 | `--filename "<name>"`（不含扩展名） |
| 搜索条件 | `-m keyword` / `journal` / `journal_keyword` / `author` / `issn` / `advanced`，配合 `-q` / `-j` / `-a` / `--issn` / `-n` / `--sort relevance` / `date`（最新优先）/ `date-asc`（最早优先，ScienceDirect 接口不支持，脚本会拒绝并说明原因） / `--date 2020-2024` / `--type FLA` / `REV` / `SCO` / `--open-access`（各模式支持范围见下方表格） |

**ScienceDirect 筛选参数按模式的支持范围**（脚本会**静默忽略**当前模式不支持的筛选参数，不会报错）：

| 模式 | 除 `-n` / `--sort` 外支持的筛选参数 | 会被忽略的参数 |
|---|---|---|
| `keyword` | `-q`、`--date`、`--type` | `-j`、`-a`、`--issn`、`--open-access` |
| `journal` | `-j`、`--date` | `-q`、`-a`、`--issn`、`--type`、`--open-access` |
| `journal_keyword` | `-j`、`-q`、`--date` | `-a`、`--issn`、`--type`、`--open-access` |
| `author` | `-a` | `-q`、`-j`、`--issn`、`--date`、`--type`、`--open-access` |
| `issn` | `--issn`、`--date` | `-q`、`-j`、`-a`、`--type`、`--open-access` |
| `advanced` | 全部：`-q`、`-j`、`-a`、`--issn`、`--date`、`--type`、`--open-access` | 无 |

**只要使用者要求开放获取（`--open-access`）、文章类型（`--type`）、日期 + 作者（`--date` + `-a`）、或同时使用多个筛选条件，一律使用 `-m advanced`**（advanced 支持全部 SD 筛选条件；不要把 `--open-access` 或 `--type` 配在其他模式上，它们会被忽略）。

**ScienceDirect 游客模式说明**：在非交互环境（AI 工具）中，**不传任何 Cookie 参数并不是游客模式**——脚本会自动用 `browser_cookie3` 读取本机 Chrome Cookie，读取为空时还会尝试通过 CDP 提取，等于隐式使用使用者的登录态。若使用者明确选择游客，须传 `--cookies "<不存在的文件路径>.json"`（脚本提示找不到文件 / 无 cookie 后按游客运行）或内容为 `{}` 的空 JSON 文件，**并且必须搭配 `--priority table`**；游客通常只能获取元数据，无法下载 PDF。
- **为什么游客不要用默认的 PDF 优先**：`--priority pdf` / `pdf-only` 的 PDF 降级链会启动调试 Chrome（策略 ①/② 调用 `_launch_chrome_with_debug`，策略 ④ 在刚启动 Chrome 时先提示登录），调试 Profile 会复制默认 Chrome Profile，可能沿用已有登录态；若检测不到机构权限，策略 ①/②/④ 会进入登录等待（每次最长 600 秒），在非交互 AI 环境里表现为长时间卡住。若使用者坚持游客 + 尝试 PDF，先明确告知会打开 Chrome 且可能等待登录，再执行。
- **严格游客需要本机 Chrome 未登录机构账号**：即使 `--priority table`，若搜索被 Cloudflare 拦截而降级 CDP 搜索（或走策略 ③ CDP PDF），脚本启动的调试 Chrome 仍会通过 `_prepare_debug_profile` 复制默认 Chrome Profile，可能复用浏览器中已有的机构登录态。若要求绝对不使用登录态，请确认 Chrome 已退出机构账号或改用未登录的 Profile。
- `--browser-cookies` 在磁盘读取为空时同样会在非交互环境自动回退到 CDP 提取。

示例（把 `<skill_dir>`、输出目录、文件名替换为实际值）：

```bash
# 关键词 + 下载 PDF + 指定代理、目录与文件名
python "<skill_dir>/scripts/sd_scraper.py" -m keyword -q "machine learning" -n 10 --browser-cookies --priority pdf --format xlsx --output "D:/papers" --filename "ml_papers" --proxy http://127.0.0.1:7897

# 期刊浏览（按时间倒序）
python "<skill_dir>/scripts/sd_scraper.py" -m journal -j "Energy" -n 50 --sort date --browser-cookies --priority pdf --output "D:/papers" --network direct

# 作者搜索（仅信息表格）
python "<skill_dir>/scripts/sd_scraper.py" -m author -a "Zhang Wei" -n 30 --browser-cookies --priority table --format xlsx --output "D:/papers"

# 高级搜索（关键词 + 年份 + 综述）
python "<skill_dir>/scripts/sd_scraper.py" -m advanced -q "deep learning" --date 2021-2024 --type REV -n 20 --browser-cookies --priority pdf --output "D:/papers" --filename "dl_review"

# 需要先登录机构账号时（推荐：把 --open-browser-login 附在完整抓取命令上，登录后自动提取 Cookie 并继续抓取）
python "<skill_dir>/scripts/sd_scraper.py" -m keyword -q "machine learning" -n 10 --open-browser-login --priority pdf --output "D:/papers"

# 仅登录、不抓取：必须用 --login-only（它会自动启用 --open-browser-login）
python "<skill_dir>/scripts/sd_scraper.py" --login-only
```

**ScienceDirect 登录说明**：

- 不要单独运行 `--open-browser-login` 且不带 `-m`：非交互环境下脚本只会打印帮助并退出，不会打开 Chrome。仅登录请用 `--login-only`，或把 `--open-browser-login` 附在完整抓取命令上。
- 两个登录参数都依赖 Playwright；未安装会报 `[错误] 需要 playwright：pip install playwright`。
- **非交互 AI 环境的等待机制**：脚本打开 Chrome 后会阻塞等待使用者登录确认（最长 10 分钟）。AI 通过非交互 Shell 运行时，脚本等待信号文件 `%TEMP%\scraper_continue.signal`（实际路径以脚本打印的 `非交互模式 — 请在以下路径创建信号文件` 为准）：请让使用者在 Chrome 完成登录后创建该文件，或**推荐让使用者在自己终端运行登录命令并在登录后按 Enter**：
  - cmd：`type nul > "%TEMP%\scraper_continue.signal"`
  - PowerShell：`New-Item -ItemType File -Path "$env:TEMP\scraper_continue.signal" -Force`
  - Git Bash：`touch "$TEMP/scraper_continue.signal"`
- **PDF 下载策略也会触发登录等待**：即使没传登录参数，只要优先级包含 PDF（`--priority pdf` / `pdf-only`），PDF 降级链中策略 ①（Chrome 策略A）、②（主方法）在检测不到机构权限时会调用同一登录等待；策略 ④（DevTools）在刚启动调试 Chrome 时会先提示登录、无权限时再次提示。每次等待最长 600 秒（策略 ④ 可能连续触发两次），未登录或游客模式下可能长时间阻塞；游客请用 `--priority table`（见上方游客模式说明）。

### INFORMS PubsOnLine

脚本：`informs_scraper.py`（中文界面）/ `informs_scraper_en.py`（英文界面）。

| 使用者回答 | 参数 |
|---|---|
| Cookie：弹出 Chrome 手动登录（最推荐） | `--chrome-login` |
| Cookie：Chrome 磁盘读取 | `--browser-cookies` |
| Cookie：Cookie JSON 文件 | `--cookies-file "<path>"` |
| Cookie：游客（不登录） | 不传任何 Cookie 参数（INFORMS 只有这种情况下才是游客；只能获取元数据，通常无法下载 PDF） |
| 搜索条件 | `-m keyword` / `journal` / `toc` / `advanced`，配合 `-q` / `-j`（期刊代码，如 `mnsc`）/ `-v` / `-i` / `--author` / `--date` / `-n` / `--sort relevance` / `date`（最新优先）/ `date-asc`（最早优先）（各模式支持范围见下方说明） |
| 是否下载 PDF | 加 `--download-pdf` 下载；**不加则仅信息表格** |
| 信息表格格式 | `--format csv`（默认）/ `json` / `xlsx` |
| 下载位置 | `-o "<dir>"` |
| 输出文件名 | 无参数，自动命名 `informs_{mode}_{timestamp}` |

**INFORMS 筛选参数按模式的支持范围**（未支持的参数会被忽略）：

- `keyword`：`-q`（可选 `-j` 限定期刊）、`--date`、`--sort`（`relevance` / `date` 最新优先 / `date-asc` 最早优先）、`-n`。
- 若使用者要求对 `journal` / `toc` 模式排序：这两个模式不支持排序（journal 按卷期时间倒序、toc 按卷期目录返回），必须向使用者说明并驳回，不得静默忽略。
- `journal`：仅 `-j`、`-n`（按时间倒序浏览）；**忽略 `--date` / `--sort` / `--author`**。
- `toc`：`-j`、`-v`、`-i`（返回该卷期全部文章）；**忽略 `-n` / `--date` / `--sort` / `--author`**。
- `advanced`：`-q`、`-j`、`--author`、`--date`、`--sort`（`relevance` / `date` 最新优先 / `date-asc` 最早优先）、`-n`（不支持 `-v` / `-i`）。
- **INFORMS 没有文章类型 / 开放获取筛选参数**：使用者要求按 type / 开放获取筛选时，先说明此限制；若必须在 ScienceDirect 做同类筛选，改用 SD `-m advanced`。需要按 `--date` / `--sort` 筛选时请用 `keyword` 或 `advanced`。

INFORMS 注意事项：

- **没有** `--proxy` / `--network` / `--priority` / `--filename` / `--output` / `--format all`，不要传这些参数。**网络方面**：INFORMS 的 `curl_cffi` Session 只读取代理环境变量（`HTTPS_PROXY` / `HTTP_PROXY`）或走 VPN TUN，**不读取 Windows/macOS 系统代理设置**——`doctor.py` 检测到的系统代理不会自动作用于 INFORMS，除非导出为环境变量；设置命令见 `references/troubleshooting.md` 第 7 节。
- **不要索取账号密码**（不要使用 `--member` / `--password`）；优先 `--chrome-login` 或 `--browser-cookies`。
- `--chrome-login` **必须与搜索参数一起使用**（如 `-m keyword -q "..."` 或 `-m journal -j mnsc`）；单独传 `--chrome-login` 会在登录流程结束后因缺少 `-q` 报错退出。其登录等待同样会阻塞等待 `%TEMP%\scraper_continue.signal`（或使用者在终端按 Enter），见上方说明。
- `--chrome-login` 由脚本自行启动 Chrome（不使用 Playwright），同样受 `references/troubleshooting.md` 第 2 节所述默认 Chrome 路径限制。
- 示例：
  ```bash
  python "<skill_dir>/scripts/informs_scraper.py" -m keyword -q "supply chain" -n 10 --browser-cookies --download-pdf --format csv -o "D:/papers"
  python "<skill_dir>/scripts/informs_scraper.py" -m journal -j mnsc -n 50 --chrome-login --download-pdf --format xlsx -o "D:/papers"
  ```

## 步骤 3：汇报结果

### ScienceDirect 输出

识别结尾总结行 `完成！成果类型：`（英文版 `Done! Outcome:`），据此**明确**告诉使用者：

- 拿到 PDF：PDF 篇数 + PDF 目录（`<输出目录>/pdfs/`）。
- 仅信息表格：明确说明未下载到 PDF（附脚本给出的原因，如未登录、无权限、Cloudflare 风控、无下载按钮等），并给出信息表格路径。
- 同时报告 `输出目录：` / `Output directory:`、`PDF 目录：` / `PDF directory:`、`信息表格：` / `Info table:`。
- **单篇自动下载 3 次失败 → 手动下载并继续下一篇（必须每次都说清楚）**：每篇论文自动最多尝试 3 次（含策略A直连；失败后最多再尝试 2 次浏览器内获取）。3 次都失败时，脚本会**在 Chrome 新标签页打开该论文的 PDF 页面供使用者手动下载**，然后**不等待、继续处理下一篇**。
  - **每出现一篇这种情况，都必须先用清楚的话告诉使用者**，例如：「第 X 篇《标题》自动下载失败，我已在 Chrome 新标签页打开它的 PDF 页面，请你手动下载并保存到 `<输出目录>/pdfs/`；我先继续处理下一篇。」
  - 不要停下来等待使用者手动保存；按同样的步骤依次处理后续每一篇。
  - 全部结束后，按结尾汇总里的 `需手动下载: N` 与论文清单，再集中列出哪些论文需要手动保存（手动下载的 PDF 不计入脚本的「成功」数）。

### INFORMS 输出

INFORMS **没有** `完成！成果类型：` / `Done! Outcome:` 总结行，也没有 `输出目录：` / `信息表格：` 标签；需从以下输出识别：

- 信息表格已保存：`[CSV] 已保存 → <path>` / `[JSON] 已保存 → <path>` / `[XLSX] 已保存 → <path>`（英文：`[CSV] Saved → <path>` 等）。
- PDF 下载：`[PDF 下载]  共 N 篇，保存至 <pdf_dir>`（英文：`[PDF Download]  N papers → <pdf_dir>`）；结尾汇总 `[完成] 成功: X  跳过: Y  失败: Z`（英文：`[Done] Success: X  Skipped: Y  Failed: Z`）；最后一行 `[全部完成]` / `[All done]`。
- 若使用者选择了不下载 PDF（命令未传 `--download-pdf`），脚本不会打印 `[PDF 下载]` 段落——这是**按使用者选择仅保存信息表格**，不是失败；汇报表格路径即可。
- 若传了 `--download-pdf`：结合 `[完成] 成功/跳过/失败` 数字汇报成功下载篇数与 `<输出目录>/pdfs/` 目录。**注意：成功数为 0 不等于没有 PDF**——跳过项里若包含 `已存在，跳过`（重跑时为已存在的有效 PDF，>10 KB），说明 `pdfs/` 里已有 PDF；汇报前先用 `ls "<输出目录>/pdfs"` 确认实际文件。只有当 `成功: 0` 且 `pdfs/` 中没有有效 PDF 时，才说明未下载到 PDF。

### 失败原因翻译与建议

- `HTTP 401` / `HTTP 403` / 无下载权限 / 被重定向到登录页 → 机构登录过期或无订阅权限 → 请使用者重新登录（ScienceDirect：`--open-browser-login` 附在完整抓取命令上，或 `--login-only`；INFORMS：`--chrome-login` 配合 `-m`/`-q`）后重试。
- `Cloudflare` / 人机验证 / JS Challenge → **先暂停并请使用者本人在 Chrome 窗口中手动完成人机验证**（见上方「使用前必须提醒」；AI 不能代替完成），同时可换用 VPN 或代理（ScienceDirect：`--proxy` 或系统代理 / VPN TUN；INFORMS：设置 `HTTPS_PROXY` / `HTTP_PROXY` 环境变量或使用 VPN TUN，见 `references/troubleshooting.md` 第 7 节）后重试；ScienceDirect 会自动降级到 CDP 搜索。**若使用本机 VPN 失败超过 3 次，按上方「验证循环网络升级」请使用者提供学校 / 机构 VPN 地址或路径并用 `probe_vpn.py` 探测，全部无效则改用 `--network direct` 原始直连**；直连仍失败时停止重试并如实告知使用者，不要陷入验证循环。
- 无下载按钮 / PDF 下载失败 / 未检测到有效 PDF → 文章可能无 PDF 权限或按钮不可用；信息表格仍可使用，可更换登录方式或网络重试。
- 搜索返回 0 条 → 关键词过窄、网络被拦或未登录；放宽条件或改用代理。

最后用 `ls "<输出目录>"`（macOS / Linux / Git Bash）或 `Get-ChildItem "<输出目录>"`（PowerShell）确认文件真实存在，再汇报实际路径；不要只复述脚本输出。

## 排错

环境自检失败、找不到 Chrome、Cookie 为 0、401 / 403、Cloudflare 风控、代理选择、只有表格没有 PDF、路径与编码等问题，先查阅 `references/troubleshooting.md`，按其中步骤引导使用者；仍无法解决时，把关键错误信息（**不含 Cookie 与密码**）反馈给使用者。

## 示例对话

**使用者**：帮我在 ScienceDirect 找 10 篇关于 machine learning 的论文，下载 PDF 到 D:/papers。

**AI**：先运行环境自检 `python "<skill_dir>/scripts/doctor.py"`，显示环境可用。然后询问：
1. 平台是 ScienceDirect 吗？（也支持 INFORMS PubsOnLine）
2. 本机 Chrome 是否已登录机构账号？Cookie 用哪种来源（自动读 Chrome 磁盘 / JSON 文件 / 先打开 Chrome 登录 / 游客）？
3. 网络方式：有本地代理地址吗（如 `http://127.0.0.1:7897`）、VPN TUN，还是国内直连？
4. 搜索条件：关键词、数量（按你说的 10 篇）、排序、年份范围、文章类型、是否仅开放获取？
5. 下载优先级：推荐 PDF 优先、失败回退信息表格；还是仅信息表格 / 仅 PDF？
6. 信息表格格式：默认 xlsx，可选 csv / json / all？
7. 下载位置：按你说的 D:/papers，确认？
8. 输出文件名：默认带时间戳，或指定一个（不含扩展名）？

**使用者**：ScienceDirect；已登录，自动读 Chrome；用 http://127.0.0.1:7897；关键词 machine learning，10 篇，按相关度，其他不限；PDF 优先；xlsx；D:/papers；文件名 ml_10。

**AI**：执行
```bash
python "<skill_dir>/scripts/sd_scraper.py" -m keyword -q "machine learning" -n 10 --browser-cookies --priority pdf --format xlsx --output "D:/papers" --filename "ml_10" --proxy http://127.0.0.1:7897
```
脚本结尾显示 `完成！成果类型：PDF 8 篇 + 信息表格`，PDF 目录为 `D:/papers/pdfs`，信息表格为 `D:/papers/ml_10.xlsx`。用 `ls "D:/papers"` 确认文件存在后汇报：

**AI（汇报）**：已完成。共拿到 8 篇 PDF（`D:/papers/pdfs/`）和信息表格 `D:/papers/ml_10.xlsx`。有 2 篇未下载到 PDF，可能是没有下载权限或按钮不可用；如需重试失败的论文，可以告诉我，并确认机构登录仍然有效。
