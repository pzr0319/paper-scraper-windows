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
python "<skill_dir>/scripts/doctor.py"
```

可选参数：

| 参数 | 作用 |
|------|------|
| `--json` | 以 JSON 输出，便于程序解析 |
| `--skip-network` | 跳过网络（VPN / 代理）检测 |
| `--skip-cookies` | 跳过 Chrome Cookie 计数 |

退出码：`0` = 必需项全部通过（结尾 `结论：环境可用`）；`1` = 缺少必需项（结尾 `结论：缺少必需项，请先运行 python scripts/setup_env.py`）。

报告标记含义：

- `[OK]`：该项正常。
- `[MISSING]`：缺失的必需项（Python、`curl_cffi`、`browser_cookie3`、脚本文件、Chrome）。必须解决。
- `[WARN]`：可选依赖未安装（`openpyxl` / `websocket` / `playwright` / `bs4` / `lxml`），或 Cookie 检测提示。按需安装。
- `[INFO]`：网络检测结果与 Chrome Cookie 数量（只统计个数，不输出值）。

### 缺依赖：setup_env.py

先向使用者说明缺了什么并征得同意，再运行：

```bash
python "<skill_dir>/scripts/setup_env.py"          # 交互确认后安装
python "<skill_dir>/scripts/setup_env.py" --yes    # 非交互环境（AI 工具）加 --yes
python "<skill_dir>/scripts/setup_env.py" --dry-run        # 只打印将要执行的命令
python "<skill_dir>/scripts/setup_env.py" --no-playwright  # 不安装 Playwright
```

安装后重新运行 `doctor.py`。若仍需手工安装：

```bash
pip install -r "<skill_dir>/requirements.txt"
```

### Playwright 只需 `pip install playwright`

Playwright 是 `doctor.py` 中的**可选依赖**，描述为「Chrome 策略A/主方法 PDF 下载」。在 ScienceDirect 中它影响：

- PDF 下载策略 ①（`download_pdfs_via_chrome`）和策略 ②（`download_pdfs` 主方法）：未安装时两者都会被跳过，只能走 ③ CDP 或 ④ DevTools；
- CDP Cookie 提取（`_ensure_cookies_with_cdp`）：未安装时退回 `browser_cookie3` 磁盘 Cookie（可能缺少 session）；
- 登录流程 `--open-browser-login` / `--login-only`：未安装会直接报 `[错误] 需要 playwright：pip install playwright` 并失败。

安装只需 `pip install playwright`：本项目通过 CDP 连接本机已启动的 Chrome 调试端口，**不需要**执行 `playwright install chromium`（部分错误信息里可能提到 chromium，可忽略）。INFORMS 不使用 Playwright。未安装时 `doctor.py` 显示 `[WARN] 可选依赖 playwright 未安装（Chrome 策略A/主方法 PDF 下载）`。

### 其他可选依赖

- `openpyxl`：导出 xlsx。缺失时 INFORMS 会回退保存 CSV；ScienceDirect 同理。
- `websocket`（安装名 `websocket-client`）：策略 ④ DevTools PDF 拦截下载；`cdp_scraper` 模块在顶层 `import websocket`，缺失时 CDP 搜索降级、策略 ③ CDP PDF 与 `doctor.py` 网络检测也会失败（`doctor.py` 提示 `检测失败: No module named 'websocket'`）。
- `bs4` + `lxml`：INFORMS 页面解析。`bs4` 缺失会导致 INFORMS 解析为空 / 无结果；`lxml` 缺失会在解析时报 `FeatureNotFound` 崩溃。**INFORMS 用户必须补齐两者**。
- `curl_cffi`、`browser_cookie3`：**必需**，不能省略。

> `doctor.py` 只在缺少**必需**依赖时返回退出码 1；缺少上述可选依赖仍会显示「环境可用」。请阅读 `[WARN] 可选依赖 ... 未安装` 行，按使用者要用的平台 / 流程，说明后果并在征得同意后运行 `setup_env.py`。

---

## 2. 找不到 Chrome

症状：`doctor.py` 显示 `[MISSING] 未找到 Chrome`，或脚本报 `[错误] 找不到 Chrome：<path>`。

处理：

1. 确认已安装 **Google Chrome**（不要用 Edge；Linux 见下方限制）。
2. 检查默认安装位置（**抓取脚本自动启动 Chrome 时按这些硬编码路径查找**）：
   - Windows：`C:/Program Files/Google/Chrome/Application/chrome.exe`（`sd_scraper.py` 的 `_launch_chrome_with_debug` 与 `informs_scraper.py` 的启动代码只认这个默认路径，不读取 `CHROME_BIN` 或 `%LOCALAPPDATA%`）
   - macOS：`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`
   - Linux：`doctor.py` 会检测 `google-chrome` / `google-chrome-stable` / `chromium` / `chromium-browser`，但两个抓取脚本的非 Windows 分支都硬编码 macOS 路径，**Linux 上无法按本文档自动启动 Chrome / 完成登录（CDP）流程，不推荐使用**。
3. **仅当前用户安装的情况**：如果 Chrome 只安装在 `%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe`，`doctor.py` 会显示 `[OK] Chrome`，但主脚本默认启动路径不包含它，登录 / 主流程启动仍会报 `[错误] 找不到 Chrome：C:/Program Files/Google/Chrome/Application/chrome.exe`（只有 `_ensure_chrome_for_cdp` 的 CDP 搜索降级 / 策略 ③ 会额外尝试 `%LOCALAPPDATA%`）。请改为**系统级默认路径安装**。
4. `CHROME_BIN` 的作用范围有限：目前只有 `doctor.py` 和 ScienceDirect 抓取脚本的 CDP 搜索降级 / 策略 ③（`_ensure_chrome_for_cdp`，中英文版）读取它；`--open-browser-login` / `--login-only`、PDF 策略 ② / ④、INFORMS `--chrome-login` 的 Chrome 启动代码以及独立工具 `extract_cookies_cdp.py` 都**不读取** `CHROME_BIN`，也不读取 `%LOCALAPPDATA%`。因此设置 `CHROME_BIN` 可能让自检通过，却无法修复抓取时的 Chrome 启动失败；请优先使用默认安装路径。
5. 修改路径 / 环境变量后**重新打开终端**（或重启 AI 工具会话）。
6. 仍找不到：请使用者确认 Chrome 能正常启动；启动日志位于 `%TEMP%\chrome_debug.log`（SD）或 `%TEMP%\chrome_informs.log`（INFORMS）。

---

## 3. 未登录机构账号（登录步骤）

脚本不绕过付费墙，只借用本机 Chrome 中已有的机构登录态。未登录时通常只能拿到元数据，无法下载 PDF。

### ScienceDirect 登录步骤

1. 打开 Chrome，访问 https://www.sciencedirect.com 。
2. 点击右上角 **Sign in** → **Access through your institution**。
3. 搜索并选择所在学校 / 机构，完成 SSO / CARSI 统一认证。
4. 确认页面右上角显示机构名称（而非个人账号或 Sign in），表示登录成功。
5. 回到终端 / 对话重试。重新登录可用以下方式：
   - **推荐（登录 + 抓取一次完成）**：把 `--open-browser-login` 附在完整抓取命令上。脚本弹出 Chrome，登录完成后通过 CDP 提取 Cookie 并继续抓取：
     ```bash
     python "<skill_dir>/scripts/sd_scraper.py" -m keyword -q "machine learning" -n 10 --open-browser-login --priority pdf --output "D:/papers"
     ```
   - **仅登录、不抓取**：必须使用 `--login-only`（它会自动启用 `--open-browser-login`）：
     ```bash
     python "<skill_dir>/scripts/sd_scraper.py" --login-only
     ```
   - **不要单独运行 `--open-browser-login` 且不带 `-m`**：在非交互环境（AI 工具）中，脚本只会打印帮助并退出，不会打开 Chrome。
   - 登录流程需要 Playwright（`pip install playwright`）；未安装会报 `[错误] 需要 playwright：pip install playwright`。
   - `--login-only` 完成后调试 Chrome 会保持打开且已登录；随后运行抓取命令时推荐仍将 `--open-browser-login` 附在完整命令上（会复用已就绪的调试 Chrome，确认后提取 Cookie 并抓取），或在磁盘 Cookie 为空时用 `--browser-cookies` 触发 CDP 提取。

### INFORMS PubsOnLine 登录步骤

1. 打开 Chrome，访问 https://pubsonline.informs.org 。
2. 通过机构访问入口（Access through your institution / 学校 VPN / 机构账号）登录。
3. 确认页面显示机构访问权限或已登录状态。
4. 推荐让脚本弹出 Chrome 窗口完成登录并提取完整 session cookie：
   ```bash
   python "<skill_dir>/scripts/informs_scraper.py" -m keyword -q "supply chain" -n 10 --chrome-login --download-pdf
   ```
   - `--chrome-login` **必须与搜索参数一起使用**（如 `-m keyword -q "..."`，或 `-m journal -j mnsc`）；单独传 `--chrome-login` 会在登录流程结束后因缺少 `-q` 报错退出。
   - `--chrome-login` 比 `--browser-cookies` 多提取 session cookie，遇到 403 时优先用它。
   - 该流程不使用 Playwright，但仍受第 2 节的 Chrome 默认路径限制。

### 登录等待机制（AI / 非交互环境）

`sd_scraper.py --login-only` / `--open-browser-login` 和 `informs_scraper.py --chrome-login` 打开 Chrome 后，会等待使用者完成登录并确认：

- 在**交互终端**（使用者自己运行）：登录后在终端按 Enter。
- 在**非交互环境**（AI 工具通过 Shell 运行）：脚本阻塞等待信号文件 `%TEMP%\scraper_continue.signal`（实际路径以脚本打印的 `非交互模式 — 请在以下路径创建信号文件` 为准；Windows 通常为 `C:\Users\<用户>\AppData\Local\Temp\scraper_continue.signal`），最长 600 秒（10 分钟）；超时后继续执行（可能未完成登录）。
- **推荐做法**：让使用者在**自己的终端**运行登录命令，登录后按 Enter；如果由 AI 运行，请以后台任务启动命令，等使用者在弹出的 Chrome 中登录完成后，在另一个终端创建信号文件：
  - cmd：`type nul > "%TEMP%\scraper_continue.signal"`
  - PowerShell：`New-Item -ItemType File -Path "$env:TEMP\scraper_continue.signal" -Force`
  - Git Bash：`touch "$TEMP/scraper_continue.signal"`
- 信号文件被检测到后会被脚本自动删除；下次登录前脚本也会清理旧信号文件。
- **PDF 下载策略也会触发同一等待**：ScienceDirect 只要优先级包含 PDF（默认 `--priority pdf` 或 `--priority pdf-only`），PDF 降级链中：
  - 策略 ①（`download_pdfs_via_chrome`）和策略 ②（`download_pdfs`）自动启动 / 连接调试 Chrome 后，若检测不到机构权限会调用 `_wait_for_login`（最长 600 秒）；
  - 策略 ④（`download_pdfs_devtools`）在刚启动调试 Chrome 时会先调用 `_prompt_login`，权限检查失败时还会再提示一次；下载过程中遇到 Elsevier CAPTCHA 人机验证时也会调用同一等待（每次最长 600 秒）；
  - 调试 Chrome 的 Profile 由 `_prepare_debug_profile` 从默认 Chrome Profile 复制，可能沿用已有登录态；若本机 Chrome 未登录，这些策略会进入等待。**游客 / 未登录用户请改用 `--priority table`**，不要用 PDF 优先，否则在非交互 AI 环境中可能长时间卡住。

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
   - 导出方法见仓库的 `docs/如何导出机构Cookie.md`；文件只用一次，不要提交到 git。
6. **先检查再重试**：`python "<skill_dir>/scripts/doctor.py" --skip-network`，确认 Cookie 计数大于 0 再抓取。
7. **游客模式（两个平台不同）**：
   - **INFORMS**：不传 `--browser-cookies` / `--chrome-login` / `--cookies-file` 即为游客，只能获取元数据，通常无法下载 PDF。
   - **ScienceDirect**：**不能靠不传参数实现游客**。非交互环境（AI 工具）下不传 Cookie 参数时，脚本会自动用 `browser_cookie3` 读取本机 Chrome Cookie，读取为空还会通过 CDP 提取——等于隐式使用使用者的登录态。若使用者明确选择游客，须传 `--cookies "<不存在的文件路径>.json"`（脚本提示找不到文件后按游客运行）或内容为 `{}` 的空 JSON 文件；此时通常只能获取元数据，无法下载 PDF。**游客必须同时指定 `--priority table`**：`--priority pdf` / `pdf-only` 会启动调试 Chrome 并可能进入登录等待（见第 3 节），在非交互环境最长阻塞 600 秒/策略。另外，CDP 搜索降级与策略 ③/④ 使用的调试 Chrome 会复制默认 Chrome Profile（`_prepare_debug_profile`），可能沿用已有机构登录；**严格游客需确认本机 Chrome 未登录机构账号**。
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
2. ScienceDirect：把 `--open-browser-login` 附在完整抓取命令上（登录后自动提取 Cookie 并继续抓取），或单独运行 `--login-only` 完成登录后再抓取；**不要**单独跑 `--open-browser-login` 且不带 `-m`（非交互环境只会打印帮助并退出）。见第 3 节。
3. INFORMS：改用 `--chrome-login`（推荐，且必须与 `-m`/`-q` 等搜索参数一起传），不要只用 `--browser-cookies`。
4. 确认文章是否开放获取（ScienceDirect 可加 `--open-access`）；非订阅文章只能保留信息表格。
5. 检查网络是否被重定向到错误的登录页（代理 / VPN 问题），必要时切换网络（见第 7 节）。
6. 降低请求频率，等待一段时间再重试；不要反复快速重试同一篇。

---

## 6. Cloudflare 风控 / 人机验证

> **重要：人机验证必须由使用者本人手动完成。** 脚本与 AI 无法代替通过 Cloudflare / CAPTCHA 人机验证，也不会自动绕过。每次使用前先提醒使用者；遇到验证页面时请停下来，请使用者在弹出的 Chrome 窗口里手动完成（勾选 / 图片验证），再按提示继续（终端按 Enter；AI / 非交互环境创建 `%TEMP%\scraper_continue.signal` 信号文件）。若验证反复出现或长时间无法通过，停止重试并检查登录状态与网络，不要陷入验证循环。

症状：

- 搜索返回 0 条，脚本提示 `TLS 指纹搜索返回 0 条结果（可能被 Cloudflare JS Challenge 拦截）`。
- 响应头含 `cf-mitigated: challenge`，或正文是 HTML 的人机验证 / Challenge 页面。
- 下载到的「PDF」其实是 HTML / 登录页（假 PDF）；脚本会按 `%PDF` 文件头与 `Content-Type` 辨别。

处理：

1. ScienceDirect 在搜索失败时会**自动降级到 CDP 搜索**（使用真实 Chrome 窗口），等待它完成即可；不要强行终止。
2. 换用 VPN / 代理（ScienceDirect：`--proxy http://127.0.0.1:7897` 或系统代理 / VPN TUN；INFORMS：设置 `HTTPS_PROXY` / `HTTP_PROXY` 或使用 VPN TUN，见第 7 节），或切换节点后重试。
3. 单独使用独立 CDP 工具（中国大陆网络更稳）：
   ```bash
   python "<skill_dir>/scripts/extract_cookies_cdp.py"
   python "<skill_dir>/scripts/cdp_scraper.py" "machine learning" 10 --download-pdfs -o "D:/papers"
   ```
4. 不要并发请求或调低延迟；脚本默认 2–5 秒随机延迟，请保持。
5. 若页面要求人机验证，**必须由使用者在真实 Chrome 中手动完成验证**（AI / 脚本不能代替，也不能自动绕过）；完成后再继续。若验证反复出现或迟迟无法通过，停止重试并告知使用者，不要让流程陷入验证循环。
6. **本机 VPN / 代理失败超过 3 次**：停止用同一方式重试，请使用者提供学校 / 机构 VPN 地址或保存地址的本地路径，运行 `python "<skill_dir>/scripts/probe_vpn.py" "<候选地址或路径>"` 探测有效路径（见第 7 节与 `SKILL.md`「验证循环网络升级」）；所有路径全部无效时回退本地原始直连（ScienceDirect `--network direct`，INFORMS 清空代理环境变量）。
7. 若仍失败，稍后再试，或请使用者手动打开文章页确认是否需要登录。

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
- 使用前先用 `python "<skill_dir>/scripts/doctor.py"` 查看 `[INFO] 网络：...` 是否识别正确。
- 若代理软件需要认证，请使用者在本机自行传入含认证信息的地址，不要把带密码的地址粘贴到对话、文档或公开日志中。

### 本机 VPN 失败超过 3 次：学校 / 机构 VPN 探测与原始直连回退

- 本机 VPN / 代理无法突破验证循环且失败**超过 3 次**后，不要继续用同一网络方式重试：请使用者提供学校或机构 VPN 地址（WebVPN 门户 URL、机构 HTTP/SOCKS 代理）或保存地址 / 配置的本地路径，然后探测：
  ```bash
  python "<skill_dir>/scripts/probe_vpn.py" "<候选地址或路径>" --json
  ```
  候选可以是代理地址、WebVPN 网址、`tun`，或包含这些地址的本地文件 / 目录；脚本会逐个探测并返回 `valid` 与建议参数。
- `kind=proxy` 且 `valid=true` → 使用 `--proxy <地址>`（INFORMS 设置 `HTTPS_PROXY` / `HTTP_PROXY`）。
- `kind=tun` 且 `valid=true` → 本机已有 VPN 虚拟网卡，使用 `--network vpn`（INFORMS 直接运行）。
- `kind=webvpn` 门户可达但需要登录 → 请使用者先在 Chrome 打开门户登录机构账号；该网址不是 HTTP 代理，不能直接传给 `--proxy`。
- **所有路径全部无效（或使用者无法提供）→ 回退到本地没有 VPN 时最原始的直连网络**：ScienceDirect 加 `--network direct` 并确认未设置 `HTTPS_PROXY` / `HTTP_PROXY`；INFORMS 清空代理环境变量后直接运行。直连仍失败时停止重试并如实告知使用者，保留信息表格。
- **INFORMS 脚本没有 `--proxy` / `--network` 参数**：其 `curl_cffi` Session 未显式设置代理，只会读取代理环境变量（`HTTPS_PROXY` / `HTTP_PROXY`）或走 VPN TUN；**不会读取 Windows / macOS 系统代理**——`doctor.py` 检测到的「Windows 系统代理」/「macOS 系统代理」不会自动作用于 INFORMS，除非把同一地址导出为环境变量。需要代理时，在运行命令的**同一个终端**里设置环境变量：

  Git Bash：
  ```bash
  HTTPS_PROXY=http://127.0.0.1:7897 HTTP_PROXY=http://127.0.0.1:7897 python "<skill_dir>/scripts/informs_scraper.py" -m keyword -q "supply chain" -n 10 --browser-cookies --download-pdf -o "D:/papers"
  ```
  PowerShell：
  ```powershell
  $env:HTTPS_PROXY="http://127.0.0.1:7897"; $env:HTTP_PROXY="http://127.0.0.1:7897"; python "<skill_dir>/scripts/informs_scraper.py" -m keyword -q "supply chain" -n 10 --browser-cookies --download-pdf -o "D:/papers"
  ```
  cmd：
  ```cmd
  set "HTTPS_PROXY=http://127.0.0.1:7897" && set "HTTP_PROXY=http://127.0.0.1:7897" && python "<skill_dir>/scripts/informs_scraper.py" -m keyword -q "supply chain" -n 10 --browser-cookies --download-pdf -o "D:/papers"
  ```

  代理地址与端口以使用者本机代理软件为准，不要猜测；若使用 VPN TUN 模式则无需设置环境变量。

---

## 8. 只拿到信息表格，没有 PDF 怎么办

> 每篇论文自动最多尝试 3 次；3 次都失败时脚本会在 Chrome 新标签页打开该论文的 PDF 页面供使用者手动下载，并继续处理下一篇（结尾 `需手动下载: N`），不会阻塞整批任务。

两个平台的默认行为不同：

- **ScienceDirect**：默认（PDF 优先）优先级下，信息表格在 PDF 下载**之前**就会保存，因此没有 PDF 不代表搜索失败。
- **INFORMS**：默认**只保存信息表格**；只有加 `--download-pdf` 才会下载 PDF。若命令没加 `--download-pdf`，没有 PDF 是预期行为。

先看脚本输出：

- **ScienceDirect**（仅 SD 有总结行）：
  - `完成！成果类型：仅信息表格（未下载到 PDF）` / `Done! Outcome: info table only (no PDF downloaded)`
  - `完成！成果类型：仅信息表格（按您的优先级跳过 PDF 下载）`（使用了 `--priority table`）
- **INFORMS**（没有 `完成！成果类型：` 总结）：
  - 信息表格：`[CSV] 已保存 → <path>` / `[JSON] 已保存 → <path>` / `[XLSX] 已保存 → <path>`（英文：`[CSV] Saved → <path>` 等）
  - PDF：`[PDF 下载]  共 N 篇，保存至 <pdf_dir>`（英文：`[PDF Download]  N papers → <pdf_dir>`）；结尾 `[完成] 成功: X  跳过: Y  失败: Z`（英文：`[Done] Success: X  Skipped: Y  Failed: Z`）；最后一行 `[全部完成]` / `[All done]`
  - 若完全没出现 `[PDF 下载]` 段落，说明命令未传 `--download-pdf`（按选择仅保存表格）。

排查顺序：

1. 确认优先级 / 开关：ScienceDirect 没有使用 `--priority table`；INFORMS 已加 `--download-pdf`。重新运行并明确使用 `--priority pdf`（SD）/ `--download-pdf`（INFORMS）。
2. 检查是否是登录 / 权限问题：查看日志中是否有 401 / 403 / 登录页重定向 / Cloudflare / 无下载按钮。
3. ScienceDirect：
   - 重新登录：把 `--open-browser-login` 附在抓取命令上或运行 `--login-only`（见第 3 节），或确认 Chrome 已登录机构账号。
   - 检查 `pdfs/` 目录下是否有有效 PDF（文件头 `%PDF`、非空）；脚本会校验文件头，避免把登录页误判为有效 PDF。
   - 若日志显示跳过策略 ① / ② 或「未安装 playwright」，`pip install playwright` 后重试（缺少 Playwright 会同时影响策略 ①、②、CDP Cookie 提取与登录流程）。
   - 重跑同一输出目录不会重复下载已存在的有效 PDF。
4. INFORMS：
   - 确认命令已加 `--download-pdf`；再用 `--chrome-login`（必须搭配 `-m`/`-q` 等搜索参数）获取完整 session cookie。
   - 查看 `[完成] 成功/跳过/失败`：跳过包括无 DOI 与**已存在的有效 PDF（>10 KB，日志显示 `已存在，跳过`）**；失败多为 401/403/429 或非 PDF 响应。**成功为 0 不一定是未下载到 PDF**：若跳过项都是已存在的 PDF，说明 `pdfs/` 里已有文件，先 `ls "<输出目录>/pdfs"` 确认；只有当 `成功: 0` 且目录中没有有效 PDF 时，才说明未下载到 PDF。
   - 确认机构订阅该期刊；403 连续 3 次会停止，需重新登录。
5. 确认文章本身是否有下载按钮 / 是否开放获取；部分最新文章或非订阅文章确实无 PDF 权限。
6. 如果确实拿不到 PDF，明确告诉使用者：已保存信息表格（给出路径，SD 看 `信息表格：`，INFORMS 看 `[CSV]/[JSON]/[XLSX] 已保存 →`），并说明可能原因；INFORMS 若未传 `--download-pdf` 要说明这是按选择仅保存表格。不要谎称下载成功。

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
| `FileNotFoundError: ... sd_scraper.py` | `<skill_dir>` 写错或未加引号 / 用错 Python 路径 | 确认 SKILL.md 所在目录，命令写成 `python "<skill_dir>/scripts/sd_scraper.py"` |
| `ModuleNotFoundError: No module named 'curl_cffi'` | 必需依赖未安装 | 征得同意后运行 `setup_env.py` |
| `No module named 'browser_cookie3'` | 必需依赖未安装 | 运行 `setup_env.py`；或 `pip install browser-cookie3` |
| `[MISSING] 未找到 Chrome` | 未安装 Chrome 或路径不在默认位置 | 按第 2 节安装到默认系统路径；`CHROME_BIN` 只对 `doctor.py` 与 SD 的 CDP 搜索/策略 ③ 有效，不修复登录/主流程启动 |
| `[错误] 找不到 Chrome：C:/Program Files/...`（但 `doctor.py` 显示 OK） | Chrome 仅装在 `%LOCALAPPDATA%`，主启动代码不读该路径 | 改为系统级默认路径安装，详见第 2 节 |
| `未能读取到有效 Cookie` / Cookie 0 个 | 未登录、Profile 不对、解密失败 | 按第 3、4 节重新登录或用 `--chrome-login` / Cookie 文件 |
| `Unable to get key for cookie decryption` | `browser_cookie3` 无法解密 Chrome Cookie | 退出 Chrome 重试，或用 CDP / `--chrome-login` |
| `HTTP 401` / `HTTP 403` / `403 权限不足` | 登录过期或无订阅权限 | 重新登录；INFORMS 用 `--chrome-login`（搭配 `-m`/`-q`）；检查订阅 |
| `连续 3 次 403，cookie 可能已失效` | INFORMS cookie 失效 | 重新登录并使用 `--chrome-login`，稍后重试 |
| `HTTP 429` | 请求过于频繁 | 等待后重试，不要降低延迟 |
| `Cloudflare` / `cf-mitigated: challenge` / 人机验证页 | Cloudflare 风控 | 用 VPN / 代理，等待自动 CDP 降级，详见第 6 节 |
| `TLS 指纹搜索返回 0 条结果` | 被 GFW / Cloudflare 拦截或关键词无结果 | 换代理 / 用 CDP 搜索；放宽关键词 |
| `响应不是 PDF` / `text/html` / 登录页 | 无权限或被重定向到登录 / 验证页 | 重新登录，检查订阅与网络 |
| `未检测到有效 PDF 文件（无法下载 PDF）` | 所有 PDF 策略失败或文章无 PDF | 参见第 8 节；信息表格仍可用 |
| `[警告] 未安装 openpyxl，回退保存为 CSV` | 缺可选依赖 `openpyxl` | `pip install openpyxl` 或 `setup_env.py` |
| `未安装 playwright` / `[错误] 需要 playwright：pip install playwright` | 缺可选依赖 Playwright | 只需 `pip install playwright`，不需要 `playwright install`；影响 SD 策略 ①/②、CDP Cookie 提取与登录流程 |
| `[WARN] 可选依赖 websocket 未安装` | 缺 `websocket-client` | `pip install websocket-client` |
| `没有抓取到任何文章` | 搜索条件无结果或网络失败 | 检查关键词、年份、期刊名；换网络重试 |
| `错误: 需要 -q 参数` / `需要 -j 参数` | 缺少对应搜索参数（INFORMS `--chrome-login` 也必须搭配搜索参数） | 按 `-m` 模式补全 `-q` / `-j` / `-a` / `--issn` |
| `等待信号文件中` / 登录后一直不继续 | 非交互登录流程等待 `%TEMP%\scraper_continue.signal` | 登录完成后按第 3 节创建信号文件，或让使用者在自己的终端运行并按 Enter |
| `UnicodeDecodeError` / 输出乱码 | Windows 终端编码非 UTF-8 | 按第 10 节设置 `PYTHONIOENCODING=utf-8` |
| `PermissionError` | 输出目录无写权限或指向文件 | 换可写目录，检查 `--output` / `-o` 路径 |
| 运行后停住不动 | 误用了 `--interactive`（或 INFORMS 不带参数运行）或在登录流程等待确认 | 不要用 `--interactive`；按 `SKILL.md` 步骤 1 在对话中询问后直接传参数；登录等待见第 3 节 |

---

## 12. 仅本地交互式工具（再次强调）

- 本 Skill 依赖本机 Chrome、本机文件系统和本地 Python 环境，**只适用于本地交互式 AI 工具**（如 Claude Code）。
- **不支持 Claude 网页端 / 手机端**等沙盒环境；无法访问本机 Chrome 登录态，无法启动本地脚本与保存本地文件。
- 如果使用者在网页端 / 手机端提出需求，请直接说明限制，建议改用本地 AI 工具按 `SKILL.md` 操作。
- 平台支持现状：Windows / macOS 可用；Linux 上抓取脚本的非 Windows 分支硬编码 macOS Chrome 路径，无法按文档自动启动 Chrome / 登录（CDP），不推荐。
