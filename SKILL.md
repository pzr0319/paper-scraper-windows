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

## 路径约定

- `<skill_dir>` = 本 `SKILL.md` 所在目录（内含 `sd_scraper.py`、`informs_scraper.py`、`doctor.py`、`setup_env.py` 等）。
- 所有命令统一写成 `python "<skill_dir>/xxx.py"`。**路径必须用双引号包裹**，以兼容 Windows 含空格 / 中文的路径。
- 命令中的中文参数、文件路径同样要用双引号包裹。

## 步骤 0：环境自检（首次使用先做）

1. 运行环境自检：
   ```bash
   python "<skill_dir>/doctor.py"
   ```
   - 退出码为 0 且结尾显示 `结论：环境可用` → 进入步骤 1。
   - 需要结构化结果可加 `--json`；只排查依赖 / 脚本时可加 `--skip-network --skip-cookies`。
2. 若出现 `[MISSING] 依赖 ...（必需：...）`：
   - 先向使用者**说明缺少哪些必需依赖**，征得同意后再安装（非交互环境加 `--yes`）：
     ```bash
     python "<skill_dir>/setup_env.py" --yes
     ```
   - 安装完成后重新运行 `doctor.py` 确认。**未经使用者同意不得自动安装。**
3. 若报告 `[MISSING] 未找到 Chrome`：按 `references/troubleshooting.md` 第 2 节安装 Chrome 到默认系统路径（`CHROME_BIN` 不能修复主流程的 Chrome 启动）。
4. 若 `[INFO] Chrome Cookie` 数量为 0：按 `references/troubleshooting.md` 引导使用者登录机构账号（ScienceDirect：把 `--open-browser-login` 附在完整抓取命令上，或运行 `--login-only`；INFORMS：`--chrome-login` 必须配合 `-m`/`-q` 等搜索参数）或改用其他 Cookie 来源。

## 步骤 1：在对话中询问使用者（必须）

**必须先问、不得静默使用默认值；用户已经说过的不要重复问。** 在对话里用中文编号列出问题，等使用者回答后再执行。表中「推荐默认」只是建议，不是替使用者做决定。

| # | 询问项 | 推荐默认 | 说明 |
|---|--------|---------|------|
| 1 | 平台 | ScienceDirect 或 INFORMS PubsOnLine | 决定使用哪组脚本与参数 |
| 2 | 登录状态 | — | 是否已在**本机 Chrome** 登录机构账号；未登录先引导登录 |
| 3 | Cookie 来源 | ScienceDirect：browser_cookie3 读 Chrome 磁盘；INFORMS：`--chrome-login` | 已登录自动读取；失败可 CDP 提取（需要 Playwright）、Cookie JSON 文件或先登录 Chrome。若使用者选择「游客」：INFORMS 不传 Cookie 参数；ScienceDirect 不能靠省略参数，见步骤 2 说明 |
| 4 | 网络环境 | 自动检测到的 VPN / 代理 | 询问是否有本地代理地址（如 `http://127.0.0.1:7897`）、VPN TUN 模式，还是国内直连 |
| 5 | 搜索条件 | — | 搜索模式（关键词 / 期刊 / 作者 / ISSN 等）、关键词、数量 `-n`（SD 默认 50，INFORMS 默认 100）、排序、年份范围、文章类型、是否仅开放获取 |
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
| Cookie：游客（不登录） | **不能省略 Cookie 参数**：传 `--cookies "<不存在的文件路径>.json"`（见下方说明） |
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
| 搜索条件 | `-m keyword` / `journal` / `journal_keyword` / `author` / `issn` / `advanced`，配合 `-q` / `-j` / `-a` / `--issn` / `-n` / `--sort relevance` 或 `date` / `--date 2020-2024` / `--type FLA` / `REV` / `SCO` / `--open-access` |

**ScienceDirect 游客模式说明**：在非交互环境（AI 工具）中，**不传任何 Cookie 参数并不是游客模式**——脚本会自动用 `browser_cookie3` 读取本机 Chrome Cookie，读取为空时还会尝试通过 CDP 提取，等于隐式使用使用者的登录态。若使用者明确选择游客，须传 `--cookies "<不存在的文件路径>.json"`（脚本提示找不到文件 / 无 cookie 后按游客运行）或内容为 `{}` 的空 JSON 文件；游客通常只能获取元数据，无法下载 PDF。`--browser-cookies` 在磁盘读取为空时同样会在非交互环境自动回退到 CDP 提取。

示例（把 `<skill_dir>`、输出目录、文件名替换为实际值）：

```bash
# 关键词 + 下载 PDF + 指定代理、目录与文件名
python "<skill_dir>/sd_scraper.py" -m keyword -q "machine learning" -n 10 --browser-cookies --priority pdf --format xlsx --output "D:/papers" --filename "ml_papers" --proxy http://127.0.0.1:7897

# 期刊浏览（按时间倒序）
python "<skill_dir>/sd_scraper.py" -m journal -j "Energy" -n 50 --browser-cookies --priority pdf --output "D:/papers" --network direct

# 作者搜索（仅信息表格）
python "<skill_dir>/sd_scraper.py" -m author -a "Zhang Wei" -n 30 --browser-cookies --priority table --format xlsx --output "D:/papers"

# 高级搜索（关键词 + 年份 + 综述）
python "<skill_dir>/sd_scraper.py" -m advanced -q "deep learning" --date 2021-2024 --type REV -n 20 --browser-cookies --priority pdf --output "D:/papers" --filename "dl_review"

# 需要先登录机构账号时（推荐：把 --open-browser-login 附在完整抓取命令上，登录后自动提取 Cookie 并继续抓取）
python "<skill_dir>/sd_scraper.py" -m keyword -q "machine learning" -n 10 --open-browser-login --priority pdf --output "D:/papers"

# 仅登录、不抓取：必须用 --login-only（它会自动启用 --open-browser-login）
python "<skill_dir>/sd_scraper.py" --login-only
```

**ScienceDirect 登录说明**：

- 不要单独运行 `--open-browser-login` 且不带 `-m`：非交互环境下脚本只会打印帮助并退出，不会打开 Chrome。仅登录请用 `--login-only`，或把 `--open-browser-login` 附在完整抓取命令上。
- 两个登录参数都依赖 Playwright；未安装会报 `[错误] 需要 playwright：pip install playwright`。
- **非交互 AI 环境的等待机制**：脚本打开 Chrome 后会阻塞等待使用者登录确认（最长 10 分钟）。AI 通过非交互 Shell 运行时，脚本等待信号文件 `%TEMP%\scraper_continue.signal`（实际路径以脚本打印的 `非交互模式 — 请在以下路径创建信号文件` 为准）：请让使用者在 Chrome 完成登录后创建该文件，或**推荐让使用者在自己终端运行登录命令并在登录后按 Enter**：
  - cmd：`type nul > "%TEMP%\scraper_continue.signal"`
  - PowerShell：`New-Item -ItemType File -Path "$env:TEMP\scraper_continue.signal" -Force`
  - Git Bash：`touch "$TEMP/scraper_continue.signal"`

### INFORMS PubsOnLine

脚本：`informs_scraper.py`（中文界面）/ `informs_scraper_en.py`（英文界面）。

| 使用者回答 | 参数 |
|---|---|
| Cookie：弹出 Chrome 手动登录（最推荐） | `--chrome-login` |
| Cookie：Chrome 磁盘读取 | `--browser-cookies` |
| Cookie：Cookie JSON 文件 | `--cookies-file "<path>"` |
| Cookie：游客（不登录） | 不传任何 Cookie 参数（INFORMS 只有这种情况下才是游客；只能获取元数据，通常无法下载 PDF） |
| 搜索条件 | `-m keyword` / `journal` / `toc` / `advanced`，配合 `-q` / `-j`（期刊代码，如 `mnsc`）/ `-v` / `-i` / `--author` / `--date` / `-n` / `--sort relevance` 或 `date` |
| 是否下载 PDF | 加 `--download-pdf` 下载；**不加则仅信息表格** |
| 信息表格格式 | `--format csv`（默认）/ `json` / `xlsx` |
| 下载位置 | `-o "<dir>"` |
| 输出文件名 | 无参数，自动命名 `informs_{mode}_{timestamp}` |

INFORMS 注意事项：

- **没有** `--proxy` / `--network` / `--priority` / `--filename` / `--output` / `--format all`，不要传这些参数；网络走系统代理 / VPN 或环境变量。
- **不要索取账号密码**（不要使用 `--member` / `--password`）；优先 `--chrome-login` 或 `--browser-cookies`。
- `--chrome-login` **必须与搜索参数一起使用**（如 `-m keyword -q "..."` 或 `-m journal -j mnsc`）；单独传 `--chrome-login` 会在登录流程结束后因缺少 `-q` 报错退出。其登录等待同样会阻塞等待 `%TEMP%\scraper_continue.signal`（或使用者在终端按 Enter），见上方说明。
- `--chrome-login` 由脚本自行启动 Chrome（不使用 Playwright），同样受 `references/troubleshooting.md` 第 2 节所述默认 Chrome 路径限制。
- 示例：
  ```bash
  python "<skill_dir>/informs_scraper.py" -m keyword -q "supply chain" -n 10 --browser-cookies --download-pdf --format csv -o "D:/papers"
  python "<skill_dir>/informs_scraper.py" -m journal -j mnsc -n 50 --chrome-login --download-pdf --format xlsx -o "D:/papers"
  ```

## 步骤 3：汇报结果

### ScienceDirect 输出

识别结尾总结行 `完成！成果类型：`（英文版 `Done! Outcome:`），据此**明确**告诉使用者：

- 拿到 PDF：PDF 篇数 + PDF 目录（`<输出目录>/pdfs/`）。
- 仅信息表格：明确说明未下载到 PDF（附脚本给出的原因，如未登录、无权限、Cloudflare 风控、无下载按钮等），并给出信息表格路径。
- 同时报告 `输出目录：` / `Output directory:`、`PDF 目录：` / `PDF directory:`、`信息表格：` / `Info table:`。

### INFORMS 输出

INFORMS **没有** `完成！成果类型：` / `Done! Outcome:` 总结行，也没有 `输出目录：` / `信息表格：` 标签；需从以下输出识别：

- 信息表格已保存：`[CSV] 已保存 → <path>` / `[JSON] 已保存 → <path>` / `[XLSX] 已保存 → <path>`（英文：`[CSV] Saved → <path>` 等）。
- PDF 下载：`[PDF 下载]  共 N 篇，保存至 <pdf_dir>`（英文：`[PDF Download]  N papers → <pdf_dir>`）；结尾汇总 `[完成] 成功: X  跳过: Y  失败: Z`（英文：`[Done] Success: X  Skipped: Y  Failed: Z`）；最后一行 `[全部完成]` / `[All done]`。
- 若使用者选择了不下载 PDF（命令未传 `--download-pdf`），脚本不会打印 `[PDF 下载]` 段落——这是**按使用者选择仅保存信息表格**，不是失败；汇报表格路径即可。
- 若传了 `--download-pdf`：结合 `[完成] 成功/跳过/失败` 数字汇报成功下载篇数与 `<输出目录>/pdfs/` 目录；成功数为 0 时明确说明未下载到 PDF。

### 失败原因翻译与建议

- `HTTP 401` / `HTTP 403` / 无下载权限 / 被重定向到登录页 → 机构登录过期或无订阅权限 → 请使用者重新登录（ScienceDirect：`--open-browser-login` 附在完整抓取命令上，或 `--login-only`；INFORMS：`--chrome-login` 配合 `-m`/`-q`）后重试。
- `Cloudflare` / 人机验证 / JS Challenge → 换用 VPN 或代理（`--proxy` 或系统代理）后重试；ScienceDirect 会自动降级到 CDP 搜索。
- 无下载按钮 / PDF 下载失败 / 未检测到有效 PDF → 文章可能无 PDF 权限或按钮不可用；信息表格仍可使用，可更换登录方式或网络重试。
- 搜索返回 0 条 → 关键词过窄、网络被拦或未登录；放宽条件或改用代理。

最后用 `ls "<输出目录>"`（macOS / Linux / Git Bash）或 `Get-ChildItem "<输出目录>"`（PowerShell）确认文件真实存在，再汇报实际路径；不要只复述脚本输出。

## 排错

环境自检失败、找不到 Chrome、Cookie 为 0、401 / 403、Cloudflare 风控、代理选择、只有表格没有 PDF、路径与编码等问题，先查阅 `references/troubleshooting.md`，按其中步骤引导使用者；仍无法解决时，把关键错误信息（**不含 Cookie 与密码**）反馈给使用者。

## 示例对话

**使用者**：帮我在 ScienceDirect 找 10 篇关于 machine learning 的论文，下载 PDF 到 D:/papers。

**AI**：先运行环境自检 `python "<skill_dir>/doctor.py"`，显示环境可用。然后询问：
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
python "<skill_dir>/sd_scraper.py" -m keyword -q "machine learning" -n 10 --browser-cookies --priority pdf --format xlsx --output "D:/papers" --filename "ml_10" --proxy http://127.0.0.1:7897
```
脚本结尾显示 `完成！成果类型：PDF 8 篇 + 信息表格`，PDF 目录为 `D:/papers/pdfs`，信息表格为 `D:/papers/ml_10.xlsx`。用 `ls "D:/papers"` 确认文件存在后汇报：

**AI（汇报）**：已完成。共拿到 8 篇 PDF（`D:/papers/pdfs/`）和信息表格 `D:/papers/ml_10.xlsx`。有 2 篇未下载到 PDF，可能是没有下载权限或按钮不可用；如需重试失败的论文，可以告诉我，并确认机构登录仍然有效。
