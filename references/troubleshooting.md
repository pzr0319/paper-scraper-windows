# Paper Scraper 排错指南

本文件供 AI 助手在运行本 Skill 遇到问题时查阅，也可以把相关小节直接转述给使用者。

> **适用范围：仅本地、可交互、能执行本地命令的 AI 工具（如 Claude Code）。**
> **不支持 Claude 网页端 / 手机端**——云端沙盒无法访问使用者本机的 Chrome 登录状态、本地文件和正在运行的 Chrome 调试端口。若使用者使用网页端 / 手机端，请说明不适用并改用本地工具。
>
> 排错过程中**不要要求使用者提供账号密码，也不要打印 / 记录 Cookie 的具体值**。只使用 `doctor.py` 的计数结果和报错类型。

---

## 1. 安装与自检（doctor.py / setup_env.py）

### 先做自检

```bash
python "<skill_dir>/doctor.py"
```

可选参数：

| 参数 | 作用 |
|------|------|
| `--json` | 以 JSON 输出，便于程序解析 |
| `--skip-network` | 跳过网络（VPN / 代理）检测 |
| `--skip-cookies` | 跳过 Chrome Cookie 计数 |

退出码：`0` = 必需项全部通过（结尾 `结论：环境可用`）；`1` = 缺少必需项（结尾 `结论：缺少必需项，请先运行 python setup_env.py`）。

报告标记含义：

- `[OK]`：该项正常。
- `[MISSING]`：缺失的必需项（Python、`curl_cffi`、`browser_cookie3`、脚本文件、Chrome）。必须解决。
- `[WARN]`：可选依赖未安装（`openpyxl` / `websocket` / `playwright` / `bs4` / `lxml`），或 Cookie 检测提示。按需安装。
- `[INFO]`：网络检测结果与 Chrome Cookie 数量（只统计个数，不输出值）。

### 缺依赖：setup_env.py

先向使用者说明缺了什么并征得同意，再运行：

```bash
python "<skill_dir>/setup_env.py"          # 交互确认后安装
python "<skill_dir>/setup_env.py" --yes    # 非交互环境（AI 工具）加 --yes
python "<skill_dir>/setup_env.py" --dry-run        # 只打印将要执行的命令
python "<skill_dir>/setup_env.py" --no-playwright  # 不安装 Playwright
```

安装后重新运行 `doctor.py`。若仍需手工安装：

```bash
pip install -r "<skill_dir>/requirements.txt"
```

### Playwright 只需 `pip install playwright`

- Playwright 是**可选依赖**，只影响 ScienceDirect 的 PDF 下载策略 ①（`download_pdfs_via_chrome`）。
- 本项目的 Playwright 连接本机已启动的 Chrome 调试端口，**不需要**执行 `playwright install chromium` 下载浏览器内核。
- 未安装时 `doctor.py` 显示 `[WARN] 可选依赖 playwright 未安装`，其他 PDF 降级链仍可工作。
- 缺失时可单独执行 `pip install playwright`（或让 `setup_env.py` 安装）。

### 其他可选依赖

- `openpyxl`：导出 xlsx。缺失时 INFORMS 会回退保存 CSV；ScienceDirect 同理。
- `websocket`（安装名 `websocket-client`）：DevTools PDF 拦截下载。
- `bs4` + `lxml`：INFORMS 页面解析。
- `curl_cffi`、`browser_cookie3`：**必需**，不能省略。

---

## 2. 找不到 Chrome

症状：`doctor.py` 显示 `[MISSING] 未找到 Chrome`，或脚本报 Chrome 路径不存在。

处理：

1. 确认已安装 **Google Chrome**（不是 Edge 或仅在浏览器里的 Chromium 临时版本）。
2. 检查常见安装位置：
   - Windows：`C:/Program Files/Google/Chrome/Application/chrome.exe`、`C:/Program Files (x86)/Google/Chrome/Application/chrome.exe`、`%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe`
   - macOS：`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`
   - Linux：`google-chrome` / `google-chrome-stable`；`doctor.py` 也识别 `chromium` / `chromium-browser`，但请确保机构登录发生在这个浏览器中
3. 装在自定义位置时，设置环境变量 `CHROME_BIN` 指向 chrome 可执行文件后重新运行 `doctor.py`：
   - cmd：`set CHROME_BIN=C:\path\to\chrome.exe`
   - PowerShell：`$env:CHROME_BIN="C:\path\to\chrome.exe"`
   - Bash：`export CHROME_BIN="/path/to/chrome"`
4. 安装 / 修改路径后**重新打开终端**（或重启 AI 工具会话）使环境变量生效。
5. 仍找不到：请使用者自行确认 Chrome 能正常启动，再重试。

---

## 3. 未登录机构账号（登录步骤）

脚本不绕过付费墙，只借用本机 Chrome 中已有的机构登录态。未登录时通常只能拿到元数据，无法下载 PDF。

### ScienceDirect 登录步骤

1. 打开 Chrome，访问 https://www.sciencedirect.com 。
2. 点击右上角 **Sign in** → **Access through your institution**。
3. 搜索并选择所在学校 / 机构，完成 SSO / CARSI 统一认证。
4. 确认页面右上角显示机构名称（而非个人账号或 Sign in），表示登录成功。
5. 回到终端 / 对话重试。也可直接让脚本打开登录窗口：
   ```bash
   python "<skill_dir>/sd_scraper.py" --open-browser-login
   ```
   使用者在弹出的 Chrome 中完成登录后，再执行抓取命令；只登录不抓取可加 `--login-only`。

### INFORMS PubsOnLine 登录步骤

1. 打开 Chrome，访问 https://pubsonline.informs.org 。
2. 通过机构访问入口（Access through your institution / 学校 VPN / 机构账号）登录。
3. 确认页面显示机构访问权限或已登录状态。
4. 推荐让脚本弹出 Chrome 窗口完成登录并提取完整 session cookie：
   ```bash
   python "<skill_dir>/informs_scraper.py" -m keyword -q "supply chain" -n 10 --chrome-login --download-pdf
   ```
   `--chrome-login` 比 `--browser-cookies` 多提取 session cookie，遇到 403 时优先用它。

### 注意事项

- Chrome 中登录的浏览器配置（Profile）必须是默认使用的那个；多 Profile 时请确认 `doctor.py` 能读到 Cookie。
- 公共电脑或多人共用 Chrome 时，注意保护个人账号；完成后退出机构与个人账号。
- 若机构订阅不含某期刊，即使已登录也无法下载该刊 PDF（只能拿元数据）。

---

## 4. Cookie 读取为空（browser_cookie3）

症状：`doctor.py` 显示 `[INFO] Chrome Cookie：ScienceDirect 0 个 / INFORMS 0 个`，脚本打印 `未能读取到有效 Cookie` / `未从 Chrome 磁盘读取到有效 Cookie`。

可能原因与处理：

1. **未在 Chrome 登录机构账号**：先按第 3 节登录。
2. **Chrome 正在运行导致 Cookie 数据库被锁定，或解密密钥不可用**：`browser_cookie3` 可能报 `Unable to get key for cookie decryption` 等错误。
   - 完全退出 Chrome 后重试；或让脚本走 CDP 提取（ScienceDirect 在读取为空时通常会自动尝试 CDP）。
   - INFORMS 直接改用 `--chrome-login`（弹出 Chrome 登录并提取完整 cookie）。
3. **Cookie 属于其他 Chrome Profile**：确认登录时使用的 Profile 是脚本读取的默认 Profile。
4. **browser_cookie3 未安装**：运行 `setup_env.py` 或 `pip install browser-cookie3`。
5. **手动 Cookie JSON 文件**：
   - ScienceDirect：`--cookies "<path>"`
   - INFORMS：`--cookies-file "<path>"`
   - 导出方法见仓库的 `如何导出机构Cookie.md`；文件只用一次，不要提交到 git。
6. **先检查再重试**：`python "<skill_dir>/doctor.py" --skip-network`，确认 Cookie 计数大于 0 再抓取。
7. **游客模式**：不传 Cookie 参数可以搜索并导出信息表格，但通常无法下载 PDF。
8. **安全**：不要把 Cookie 文件内容、Cookie 值粘贴到对话或日志中；脚本也只统计数量，不输出值。

---

## 5. 401 / 403：登录过期或无权限

常见输出：

- `HTTP 401`、`HTTP 403`
- `403 权限不足（登录已过期？）`
- `连续 3 次 403，cookie 可能已失效`（INFORMS 会在连续 403 后停止）
- 响应被重定向到登录页 / CARSI / IdP，或正文是 `sign in`、`login`、`captcha`

原因：

- 机构登录 Session 过期（通常几天到几周）；或浏览器中切换了账号。
- 当前机构没有该期刊 / 文章的订阅权限。
- Cookie 来源不完整（`browser_cookie3` 磁盘 cookie 有时缺少 session）。

处理：

1. 请使用者在 Chrome 中重新登录机构账号，确认右上角显示机构名称。
2. ScienceDirect：重新运行 `python "<skill_dir>/sd_scraper.py" --open-browser-login`，完成登录后再抓取。
3. INFORMS：改用 `--chrome-login`（推荐），不要只用 `--browser-cookies`。
4. 确认文章是否开放获取（ScienceDirect 可加 `--open-access`）；非订阅文章只能保留信息表格。
5. 检查网络是否被重定向到错误的登录页（代理 / VPN 问题），必要时切换网络（见第 7 节）。
6. 降低请求频率，等待一段时间再重试；不要反复快速重试同一篇。

---

## 6. Cloudflare 风控 / 人机验证

症状：

- 搜索返回 0 条，脚本提示 `TLS 指纹搜索返回 0 条结果（可能被 Cloudflare JS Challenge 拦截）`。
- 响应头含 `cf-mitigated: challenge`，或正文是 HTML 的人机验证 / Challenge 页面。
- 下载到的「PDF」其实是 HTML / 登录页（假 PDF）；脚本会按 `%PDF` 文件头与 `Content-Type` 辨别。

处理：

1. ScienceDirect 在搜索失败时会**自动降级到 CDP 搜索**（使用真实 Chrome 窗口），等待它完成即可；不要强行终止。
2. 换用 VPN / 代理（`--proxy http://127.0.0.1:7897` 或系统代理 / VPN TUN），或切换节点后重试。
3. 单独使用独立 CDP 工具（中国大陆网络更稳）：
   ```bash
   python "<skill_dir>/extract_cookies_cdp.py"
   python "<skill_dir>/cdp_scraper.py" "machine learning" 10 --download-pdfs -o "D:/papers"
   ```
4. 不要并发请求或调低延迟；脚本默认 2–5 秒随机延迟，请保持。
5. 若页面要求人机验证，请使用者在真实 Chrome 中手动完成验证后再继续。
6. 若仍失败，稍后再试，或请使用者手动打开文章页确认是否需要登录。

---

## 7. VPN / 代理如何选择（--proxy / --network）

原则：**先询问使用者，由使用者决定**；自动检测只作为默认建议。

ScienceDirect（`sd_scraper.py` / `sd_scraper_en.py`）支持：

| 使用者情况 | 参数 |
|---|---|
| 有本地 HTTP 代理（如 Clash / v2ray 的 7897 端口） | `--proxy http://127.0.0.1:7897` |
| 使用 VPN TUN 虚拟网卡（无需代理地址） | `--network vpn` |
| 国内网络直连（不走代理） | `--network direct` |
| 没有要求 / 未指定 | 脚本自动检测 VPN / 代理（优先），否则国内直连 |

说明：

- `--proxy` 优先级高于自动检测，也会用于启动 Chrome 的 `--proxy-server` 与 `curl_cffi` 请求。
- `--network vpn` 在有检测到的代理时用检测到的代理；否则按 VPN TUN 路由处理（不额外注入代理参数）。
- `--network direct` 明确不使用代理，适合校园网 / 机构 VPN 已全局接管的情况。
- 代理地址要包含 `http://`（不写时脚本会自动补 `http://`）；端口以使用者本地代理软件设置为准，不要猜测。
- 使用前先用 `python "<skill_dir>/doctor.py"` 查看 `[INFO] 网络：...` 是否识别正确。
- 若代理软件需认证，使用 `http://user:pass@host:port` 形式（注意不要泄露到公开日志）。
- **INFORMS 脚本没有 `--proxy` / `--network` 参数**：它走系统代理 / VPN 或环境变量（`HTTPS_PROXY` / `HTTP_PROXY`）。需要指定代理时，请设置环境变量或开启系统代理 / VPN。

---

## 8. 只拿到信息表格，没有 PDF 怎么办

在默认（PDF 优先）优先级下，信息表格在 PDF 下载**之前**就会保存，因此没有 PDF 不代表搜索失败。先看脚本结尾：

- `完成！成果类型：仅信息表格（未下载到 PDF）` / `Done! Outcome: info table only (no PDF downloaded)`
- 或 `完成！成果类型：仅信息表格（按您的优先级跳过 PDF 下载）`（使用了 `--priority table`）

排查顺序：

1. 确认没有使用 `--priority table`（或 INFORMS 没加 `--download-pdf`）。重新运行并明确使用 `--priority pdf`（SD）/ `--download-pdf`（INFORMS）。
2. 检查是否是登录 / 权限问题：查看日志中是否有 401 / 403 / 登录页重定向 / Cloudflare / 无下载按钮。
3. ScienceDirect：
   - 重新登录：`--open-browser-login`，或确认 Chrome 已登录机构账号。
   - 检查 `pdfs/` 目录下是否有有效 PDF（文件头 `%PDF`、非空）；脚本会校验文件头，避免把登录页误判为有效 PDF。
   - 若日志显示「未安装 playwright」，可 `pip install playwright` 后重试（仅影响策略 ①）。
   - 重跑同一输出目录不会重复下载已存在的有效 PDF。
4. INFORMS：
   - 用 `--chrome-login` 获取完整 session cookie，再加 `--download-pdf`。
   - 确认机构订阅该期刊；403 连续 3 次会停止，需重新登录。
5. 确认文章本身是否有下载按钮 / 是否开放获取；部分最新文章或非订阅文章确实无 PDF 权限。
6. 如果确实拿不到 PDF，明确告诉使用者：已保存信息表格（给出路径），并说明可能原因；不要谎称下载成功。

---

## 9. 输出目录与文件名

- **下载位置**：
  - ScienceDirect：`--output "<dir>"`（最高优先级）；未指定时默认是**启动命令时的当前目录**。
  - INFORMS：`-o "<dir>"`；未指定时默认当前目录。
  - 输出目录可以含空格 / 中文，命令中必须加双引号。
- **PDF 目录**：两个平台都保存在 `<输出目录>/pdfs/`。
- **信息表格文件名**：
  - ScienceDirect：`--filename "<name>"`（不含扩展名）；未指定时自动带时间戳，如 `keyword_machine_learning_20261225_120000.xlsx`。
  - INFORMS：无 `--filename` 参数，自动命名 `informs_{mode}_{timestamp}.{ext}`（如 `informs_keyword_20261225_120000.csv`）。
- **格式**：
  - ScienceDirect：`--format xlsx`（默认）/ `csv` / `json` / `all`。
  - INFORMS：`--format csv`（默认）/ `json` / `xlsx`；无 `all`。
  - 缺少 `openpyxl` 时 xlsx 会回退为 CSV（INFORMS 会提示）。
- **确认文件存在**：
  ```bash
  ls "<输出目录>"
  ls "<输出目录>/pdfs"
  ```
  PowerShell 用 `Get-ChildItem "<输出目录>"`。
- 若报 `PermissionError` 或无法创建目录：换一个有写权限的目录（如 `D:/papers` 或用户主目录），检查路径是否指向文件而非文件夹。

---

## 10. Windows 终端乱码 / 编码问题

症状：中文输出乱码、`UnicodeDecodeError`、CSV 在 Excel 中乱码。

处理：

- 在运行脚本前设置 UTF-8 输出：
  - cmd：`set PYTHONIOENCODING=utf-8`
  - PowerShell：`$env:PYTHONIOENCODING="utf-8"`
  - Git Bash / Bash：`export PYTHONIOENCODING=utf-8`
- 还可在终端执行 `chcp 65001` 切换到 UTF-8 代码页。
- Python 脚本读取子进程输出时设置 `encoding="utf-8"`（测试中即使用 `PYTHONIOENCODING=utf-8`）。
- 两个平台的 CSV 都以 `utf-8-sig` 写出（带 BOM），Excel 通常可直接打开；如仍乱码，可用 Excel「数据 → 从文本/CSV」并选择 UTF-8 导入，或检查是否打开了错误的文件。
- 路径含中文 / 空格时始终加双引号；必要时使用正斜杠 `D:/papers` 或原样 Windows 路径。
- 若终端本身字体无法显示某些符号，不影响文件内容；以实际输出文件为准。

---

## 11. 常见错误信息对照表

| 现象 / 错误信息 | 可能原因 | 处理 |
|---|---|---|
| `FileNotFoundError: ... sd_scraper.py` | `<skill_dir>` 写错或未加引号 / 用错 Python 路径 | 确认 SKILL.md 所在目录，命令写成 `python "<skill_dir>/sd_scraper.py"` |
| `ModuleNotFoundError: No module named 'curl_cffi'` | 必需依赖未安装 | 征得同意后运行 `setup_env.py` |
| `No module named 'browser_cookie3'` | 必需依赖未安装 | 运行 `setup_env.py`；或 `pip install browser-cookie3` |
| `[MISSING] 未找到 Chrome` | 未安装 Chrome 或路径不在默认位置 | 按第 2 节设置 `CHROME_BIN` 或安装 Chrome |
| `未能读取到有效 Cookie` / Cookie 0 个 | 未登录、Profile 不对、解密失败 | 按第 3、4 节重新登录或用 `--chrome-login` / Cookie 文件 |
| `Unable to get key for cookie decryption` | `browser_cookie3` 无法解密 Chrome Cookie | 退出 Chrome 重试，或用 CDP / `--chrome-login` |
| `HTTP 401` / `HTTP 403` / `403 权限不足` | 登录过期或无订阅权限 | 重新登录；INFORMS 用 `--chrome-login`；检查订阅 |
| `连续 3 次 403，cookie 可能已失效` | INFORMS cookie 失效 | 重新登录并使用 `--chrome-login`，稍后重试 |
| `HTTP 429` | 请求过于频繁 | 等待后重试，不要降低延迟 |
| `Cloudflare` / `cf-mitigated: challenge` / 人机验证页 | Cloudflare 风控 | 用 VPN / 代理，等待自动 CDP 降级，详见第 6 节 |
| `TLS 指纹搜索返回 0 条结果` | 被 GFW / Cloudflare 拦截或关键词无结果 | 换代理 / 用 CDP 搜索；放宽关键词 |
| `响应不是 PDF` / `text/html` / 登录页 | 无权限或被重定向到登录 / 验证页 | 重新登录，检查订阅与网络 |
| `未检测到有效 PDF 文件（无法下载 PDF）` | 所有 PDF 策略失败或文章无 PDF | 参见第 8 节；信息表格仍可用 |
| `[警告] 未安装 openpyxl，回退保存为 CSV` | 缺可选依赖 `openpyxl` | `pip install openpyxl` 或 `setup_env.py` |
| `未安装 playwright` / `No module named 'playwright'` | 缺可选依赖 Playwright | 只需 `pip install playwright`，不需要 `playwright install` |
| `[WARN] 可选依赖 websocket 未安装` | 缺 `websocket-client` | `pip install websocket-client` |
| `没有抓取到任何文章` | 搜索条件无结果或网络失败 | 检查关键词、年份、期刊名；换网络重试 |
| `错误: 需要 -q 参数` / `需要 -j 参数` | 缺少对应搜索参数 | 按 `-m` 模式补全 `-q` / `-j` / `-a` / `--issn` |
| `UnicodeDecodeError` / 输出乱码 | Windows 终端编码非 UTF-8 | 按第 10 节设置 `PYTHONIOENCODING=utf-8` |
| `PermissionError` | 输出目录无写权限或指向文件 | 换可写目录，检查 `--output` / `-o` 路径 |
| 运行后停住不动 | 误用了 `--interactive`（或 INFORMS 不带参数运行）或等待手动登录 | 不要用 `--interactive`；按 `SKILL.md` 步骤 1 在对话中询问后直接传参数 |

---

## 12. 仅本地交互式工具（再次强调）

- 本 Skill 依赖本机 Chrome、本机文件系统和本地 Python 环境，**只适用于本地交互式 AI 工具**（如 Claude Code）。
- **不支持 Claude 网页端 / 手机端**等沙盒环境；无法访问本机 Chrome 登录态，无法启动本地脚本与保存本地文件。
- 如果使用者在网页端 / 手机端提出需求，请直接说明限制，建议改用本地 AI 工具按 `SKILL.md` 操作。
