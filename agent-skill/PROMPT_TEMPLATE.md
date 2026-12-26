# Paper Scraper Skill 下载与使用提示词模板

> 把下面的提示词复制到 **Claude Code 等本地、可执行命令的 AI 工具** 中使用。
> 本 Skill **仅支持本地交互式 AI 工具**；Claude 网页端 / 手机端等无法访问本机 Chrome 与本地文件的环境不支持。

---

## 零、小白 / 首次使用引导提示词（推荐第一次用的人复制）

```text
我是第一次使用 paper-scraper Skill，请一步一步耐心引导我，不要一次丢给我一堆术语：
1. 先用通俗的话告诉我这个 Skill 能做什么、我需要提前准备什么（本机 Chrome 已登录机构账号、人机验证需要我本人手动完成等）；
2. 帮我运行环境自检；如果缺少依赖、找不到 Chrome 或没登录，请用大白话解释原因，征得我同意后再处理；
3. 一项一项地问我「你想查找什么文献」相关的检索要求（平台、关键词/主题、数量、排序、下载优先级、表格格式、保存位置、网络与登录方式），每项都给出选项和例子；我不懂的地方请解释并给我推荐；
4. 把整理好的方案复述给我确认后，再开始搜索；
5. 执行过程中如果需要我手动完成人机验证、登录或手动下载某篇 PDF，请明确告诉我该在哪个 Chrome 窗口操作、做完后怎么回复你；
6. 结束后请耐心告诉我拿到了哪些文件、还需要我做什么，以及下一步建议。
```

---

## 一、首次下载 + 安装 + 环境自检（复制整段发给 AI）

```text
请帮我下载并安装 paper-scraper Skill：
1. 从 GitHub 仓库 https://github.com/pzr0319/paper-scraper-windows 获取最新代码（git clone 或下载 zip 均可）；
2. 把仓库中的 agent-skill/ 目录复制到 Claude Code 的 skills 目录 ~/.claude/skills/paper-scraper
   （Windows 路径为 %USERPROFILE%\.claude\skills\paper-scraper），确保 SKILL.md 位于该目录根目录；
3. 运行环境自检：python "~/.claude/skills/paper-scraper/scripts/doctor.py"
   （Windows 下把 ~ 换成实际用户目录），把检查结果告诉我；如有缺失依赖或未找到 Chrome，请说明原因，并在我同意后再安装或处理；
4. 安装完成后提醒我：新安装的 Skill 需要重启 Claude Code 会话才会被发现，并告诉我重启后怎么触发它；
5. 重启后我第一次使用这个 Skill 时，请先问我「你想查找什么文献？」，并按 SKILL.md 的步骤 1 逐项询问完整检索要求（平台、关键词/主题、数量、排序标准、年份、下载优先级、表格格式、保存位置、登录与网络方式等），不要替我预设关键词，也不要用示例关键词（如 machine learning / digital transformation）直接开始搜索。
```

手工安装命令（供参考，Git Bash / macOS / Linux）：

```bash
git clone https://github.com/pzr0319/paper-scraper-windows
mkdir -p ~/.claude/skills
cp -r paper-scraper-windows/agent-skill ~/.claude/skills/paper-scraper
python ~/.claude/skills/paper-scraper/scripts/doctor.py
```

Windows PowerShell：

```powershell
git clone https://github.com/pzr0319/paper-scraper-windows
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse -Force "paper-scraper-windows\agent-skill" "$env:USERPROFILE\.claude\skills\paper-scraper"
python "$env:USERPROFILE\.claude\skills\paper-scraper\scripts\doctor.py"
```

---

## 二、日常使用：文献检索与 PDF 下载（复制后修改参数）

```text
请使用 paper-scraper Skill 帮我检索并下载论文：

- 平台：ScienceDirect（或 INFORMS PubsOnLine）
- 检索模式：keyword / journal / journal_keyword / author / issn / advanced
- 检索主题 / 关键词：<填写你的关键词或检索式>
- 数量：<例如 10>
- 排序：<相关度 relevance / 最新优先 date / 最早优先 date-asc>
- 年份范围：<例如 2020-2024，可留空>
- 文章类型：<FLA / REV / SCO，可留空>
- 是否仅开放获取：<是 / 否>
- 下载优先级：PDF 优先，失败回退信息表格（或：仅信息表格 / 仅 PDF）
- 信息表格格式：xlsx（或 csv / json / all）
- 下载位置：<例如 D:/papers，留空则使用启动命令时的当前目录>
- 输出文件名：<可选；仅 ScienceDirect 支持>
- 登录方式：已在本机 Chrome 登录机构账号，自动读取 Cookie
- 网络方式：自动检测本机 VPN/代理（或写明：代理地址 http://127.0.0.1:7897 / 学校 VPN 等）
```

> 使用前请按 Skill 要求先提醒我：**出现 Cloudflare / 人机验证时，必须由我本人在 Chrome 窗口中手动完成验证**。
> 若某篇论文自动下载连续 3 次失败，请在 Chrome 新标签页打开它的 PDF 页面让我手动下载，并继续处理下一篇。

### 最小版（只给主题，其余由 AI 先询问）

```text
请使用 paper-scraper Skill 帮我找关于「<你的主题>」的 ScienceDirect 论文，下载 PDF 到「<目录>」。
开始前请先按 Skill 要求向我询问完整的检索要求；我不回答之前不要搜索，也不要替我预设关键词或直接使用示例参数。
```

### 示例 1：ScienceDirect 关键词 + PDF 优先

```text
使用 paper-scraper Skill：在 ScienceDirect 按关键词「digital transformation」检索，
只要最新优先（date）的 10 篇、2020-2024 年，PDF 优先（失败回退 xlsx 信息表格），
下载到 D:/papers，使用本机 Chrome 已登录的机构账号。
```

### 示例 2：INFORMS PubsOnLine

```text
使用 paper-scraper Skill：在 INFORMS PubsOnLine 的 Management Science（期刊代码 mnsc）
按关键词「supply chain」检索最新优先的 20 篇，下载 PDF 并导出 CSV 到 D:/papers，
通过弹出 Chrome 窗口手动登录机构账号。
```

---

## 三、常见追问 / 排错提示词（按需复制）

```text
环境自检有缺失，请帮我解释每一项并告诉我怎么修复。
```

```text
我的检索被 Cloudflare 拦截 / 出现人机验证 / 一直卡在验证循环，
请按 Skill 的流程告诉我该怎么处理；需要我手动验证或提供学校 VPN 时请直接说清楚。
```

```text
本机 VPN 已经失败超过 3 次，请按 Skill 的「验证循环网络升级」流程引导我提供学校/机构 VPN 地址或路径，
并用 probe_vpn.py 探测有效路径；如果都无效，再回退到不使用 VPN 的原始直连。
```

```text
下载结束了，请汇报：拿到了几篇 PDF、哪些需要我手动下载、信息表格在哪里，
以及每篇失败论文的原因。
```

---

## 四、注意事项

- 仅适用于本地、可交互、能执行本地命令的 AI 工具（如 Claude Code）；**不支持 Claude 网页端 / 手机端**。
- 请勿向 AI 提供或粘贴账号密码；脚本只借用本机 Chrome 中已登录的机构账号。
- 仅下载你所在机构订阅或开放获取的论文，遵守出版商的条款与机构规定。
- 人机验证必须由使用者本人在 Chrome 窗口中手动完成；AI 与脚本不能代替通过。
- 每篇论文自动最多尝试 3 次；仍失败会打开 PDF 页面供手动下载并继续下一篇，结束后按清单集中告知。
