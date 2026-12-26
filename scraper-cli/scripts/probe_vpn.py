#!/usr/bin/env python
"""探测学校/机构 VPN 路径是否有效（验证循环升级流程用）。

何时使用：
  本机自带的 VPN / 代理超过 3 次仍无法突破网站的人机验证循环时，
  请使用者提供其学校或机构的 VPN 地址，或保存这些地址的本地路径，
  用本脚本逐个探测有效路径；若所有路径都无效，则回退到不使用 VPN 的
  本地原始网络直连（ScienceDirect 用 --network direct，INFORMS 清空代理环境变量）。

候选形式：
  - HTTP / SOCKS 代理：http://host:port、socks5://host:port、host:port
  - VPN TUN：tun（检查本机是否存在 VPN 虚拟网卡）
  - WebVPN / 机构门户网址：https://xxx.vpn.xxx.edu.cn/
  - 本地文件或目录路径：读取其中的 URL / host:port 候选后逐个探测

用法：
  python probe_vpn.py "http://127.0.0.1:7897"
  python probe_vpn.py "https://lib-scau-edu-cn-s.vpn.scau.edu.cn/" "http://proxy.school.edu.cn:8080"
  python probe_vpn.py "/path/to/vpn_addresses.txt"
  python probe_vpn.py --json "tun"
"""

import argparse
import json
import os
import re
import sys

TARGET_URL = "https://www.sciencedirect.com/"

CHALLENGE_SIGNALS = (
    "just a moment", "challenge-platform", "cf-browser-verification",
    "verify you are human", "are you a robot", "robot or human",
    "请稍候", "challenge-error-text",
)

_LOGIN_SIGNALS = (
    "/portal/", "/login", "login", "sign in", "统一身份认证",
    "authserver", "sso", "loading...",
)

_URL_RE = re.compile(r"https?://[^\s\"'<>，。；;]+", re.I)
_HOSTPORT_RE = re.compile(
    r"(?<![/\w.])((?:[A-Za-z0-9-]+\.)*[A-Za-z0-9-]+:\d{2,5})(?![/\w.])"
)
_TEXT_EXTS = (".txt", ".md", ".json", ".conf", ".cfg", ".ini",
              ".ovpn", ".yaml", ".yml", ".url", ".env")


def classify_candidate(candidate):
    """判断候选项类型：proxy / tun / webvpn / unknown。"""
    cand = (candidate or "").strip().strip('"\'')
    if not cand:
        return "unknown"
    low = cand.lower()
    if low in ("tun", "vpn", "vpn-tun", "tun-mode"):
        return "tun"
    m = re.match(r"^(?P<scheme>[a-z][a-z0-9+.-]*)://(?P<rest>.+)$", cand, re.I)
    if m:
        scheme = m.group("scheme").lower()
        hostpart = m.group("rest").split("/", 1)[0]
        authority = hostpart.rsplit("@", 1)[-1]
        host = authority.split(":", 1)[0].lower()
        if scheme.startswith("socks"):
            return "proxy"
        explicit_port = ":" in authority
        if host in ("localhost", "127.0.0.1", "::1"):
            return "proxy"
        if explicit_port and scheme in ("http", "https"):
            if ".vpn." in host or "webvpn" in host:
                return "webvpn"
            return "proxy"
        return "webvpn"
    if _HOSTPORT_RE.fullmatch(cand):
        return "proxy"
    return "unknown"


def normalize_proxy(candidate):
    cand = (candidate or "").strip().strip('"\'')
    if cand and "://" not in cand:
        cand = "http://" + cand
    return cand


def extract_candidates_from_text(text):
    """从文本（如导出的配置/地址清单）中提取 URL 与 host:port 候选。"""
    out = []
    seen = set()

    def add(c):
        c = (c or "").strip().strip('"\'')
        if c and c not in seen:
            seen.add(c)
            out.append(c)

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "//", ";")):
            continue
        if "=" in line and not line.lower().startswith(("http://", "https://", "socks")):
            line = line.split("=", 1)[1].strip()
        low = line.lower()
        if low.startswith(("remote ", "server ")):
            parts = line.split()
            if len(parts) >= 3 and parts[2].isdigit():
                add(f"{parts[1]}:{parts[2]}")
                continue
        found_any = False
        for m in _URL_RE.finditer(line):
            add(m.group(0).rstrip(").,]，。；;"))
            found_any = True
        for m in _HOSTPORT_RE.finditer(line):
            hp = m.group(1)
            if not any(hp == u or hp in u for u in out):
                add(hp)
            found_any = True
        if not found_any:
            token = line.split()[0]
            if token.lower() not in ("tun", "vpn", "vpn-tun") and (
                    "." in token or "://" in token):
                add(token)
    return out


def extract_candidates_from_path(path):
    """从本地文件或目录读取候选 VPN 地址。"""
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                return extract_candidates_from_text(f.read())
        except OSError:
            return []
    if os.path.isdir(path):
        out = []
        seen = set()
        visited = 0
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not d.startswith(".")][:20]
            for name in files:
                if not name.lower().endswith(_TEXT_EXTS):
                    continue
                visited += 1
                if visited > 200:
                    return out
                fp = os.path.join(root, name)
                try:
                    if os.path.getsize(fp) > 2 * 1024 * 1024:
                        continue
                    with open(fp, encoding="utf-8", errors="ignore") as f:
                        for c in extract_candidates_from_text(f.read()):
                            if c not in seen:
                                seen.add(c)
                                out.append(c)
                except OSError:
                    continue
        return out
    return []


def extract_candidates(items):
    """展开命令行给出的候选：本地路径读取内容，其余按原样作为候选项。"""
    out = []
    seen = set()

    def add(c):
        c = (c or "").strip().strip('"\'')
        if c and c not in seen:
            seen.add(c)
            out.append(c)

    for item in items or []:
        item = (item or "").strip()
        if not item:
            continue
        if os.path.exists(item):
            found = extract_candidates_from_path(item)
            if found:
                for c in found:
                    add(c)
                continue
        add(item)
    return out


def _http_get(url, proxy=None, timeout=15):
    """用 curl_cffi 发起请求；proxy 非空时经该代理访问。"""
    from curl_cffi import requests as curl_requests
    if proxy:
        session = curl_requests.Session(impersonate="chrome124", proxy=proxy)
        return session.get(url, timeout=timeout, allow_redirects=True)
    return curl_requests.get(url, impersonate="chrome124",
                             timeout=timeout, allow_redirects=True)


def is_challenge_response(status, headers, text):
    """判断响应是否为 Cloudflare / 人机验证页面。"""
    hdrs = {}
    for k, v in (headers or {}).items():
        hdrs[str(k).lower()] = str(v).lower()
    if "challenge" in hdrs.get("cf-mitigated", ""):
        return True
    low = (text or "")[:20000].lower()
    if any(s in low for s in CHALLENGE_SIGNALS):
        return True
    return status in (403, 429, 503) and ("cloudflare" in low or "cf-" in low)


def probe_proxy(proxy, fetcher=None, timeout=15, target_url=TARGET_URL):
    """探测 HTTP / SOCKS 代理是否可用。返回结构化结果 dict。"""
    fetcher = fetcher or _http_get
    proxy = normalize_proxy(proxy)
    result = {
        "candidate": proxy, "kind": "proxy", "valid": False, "reachable": False,
        "status": "unreachable", "detail": "", "suggestion": "",
    }
    try:
        resp = fetcher(target_url, proxy=proxy, timeout=timeout)
    except Exception as exc:
        result["detail"] = f"连接失败: {type(exc).__name__}: {exc}"
        return result
    status = int(getattr(resp, "status_code", 0) or 0)
    headers = getattr(resp, "headers", {}) or {}
    text = str(getattr(resp, "text", "") or "")
    result["http_status"] = status
    result["reachable"] = True
    if is_challenge_response(status, headers, text):
        result["status"] = "blocked"
        result["detail"] = f"代理可达，但被 Cloudflare 人机验证拦截（HTTP {status}）"
        return result
    if 200 <= status < 400:
        result.update(valid=True, status="ok",
                      detail=f"代理可用（HTTP {status}）",
                      suggestion=f"--proxy {proxy}")
    elif status in (401, 403):
        result.update(status="denied",
                      detail=f"代理可达但被拒绝（HTTP {status}，可能无权限或需登录）")
    else:
        result.update(status="http_error", detail=f"代理返回异常状态 HTTP {status}")
    return result


def probe_vpn_portal(url, fetcher=None, timeout=15):
    """探测学校 / 机构 WebVPN 门户是否可达、是否跳转登录页。"""
    fetcher = fetcher or _http_get
    result = {
        "candidate": url, "kind": "webvpn", "valid": False, "reachable": False,
        "status": "unreachable", "detail": "", "suggestion": "",
    }
    try:
        resp = fetcher(url, proxy=None, timeout=timeout)
    except Exception as exc:
        result["detail"] = f"无法访问: {type(exc).__name__}: {exc}"
        return result
    status = int(getattr(resp, "status_code", 0) or 0)
    final_url = str(getattr(resp, "url", "") or url)
    text = str(getattr(resp, "text", "") or "")
    result["http_status"] = status
    result["final_url"] = final_url
    if status <= 0 or status >= 500:
        result["status"] = "unreachable"
        result["detail"] = f"门户返回 HTTP {status}"
        return result
    result["reachable"] = True
    joined = (final_url + " " + text[:3000]).lower()
    login_like = any(s in joined for s in _LOGIN_SIGNALS)
    if login_like and "sciencedirect" not in final_url.lower():
        result["status"] = "portal_login"
        result["detail"] = ("学校/机构 WebVPN 门户可达，但需要登录；它不是 HTTP 代理，"
                            "不能直接用于脚本下载")
        result["suggestion"] = ("请使用者在 Chrome 中打开该门户登录机构账号后重试；"
                                "若要让脚本直接走该 VPN，请提供本地代理地址（--proxy）"
                                "或连接 VPN TUN 客户端（--network vpn）")
    else:
        result["status"] = "portal_reachable"
        result["detail"] = f"学校/机构门户可达（HTTP {status}）"
        result["suggestion"] = "若为 WebVPN 门户，请先在 Chrome 登录机构账号后再使用"
    return result


def probe_tun(tun_detector=None):
    """探测本机是否存在 VPN TUN 虚拟网卡。"""
    detector = tun_detector
    if detector is None:
        try:
            from cdp_scraper import _detect_vpn_adapter as detector
        except Exception as exc:
            return {
                "candidate": "tun", "kind": "tun", "valid": False, "reachable": False,
                "status": "unknown", "detail": f"无法检测 VPN 虚拟网卡: {exc}",
                "suggestion": "",
            }
    try:
        adapter = detector()
    except Exception as exc:
        return {
            "candidate": "tun", "kind": "tun", "valid": False, "reachable": False,
            "status": "unknown", "detail": f"无法检测 VPN 虚拟网卡: {exc}",
            "suggestion": "",
        }
    if adapter:
        return {
            "candidate": "tun", "kind": "tun", "valid": True, "reachable": True,
            "status": "ok", "detail": f"检测到 VPN 虚拟网卡: {adapter}",
            "suggestion": "--network vpn",
        }
    return {
        "candidate": "tun", "kind": "tun", "valid": False, "reachable": False,
        "status": "no_adapter", "detail": "未检测到 VPN 虚拟网卡（TUN 模式未连接）",
        "suggestion": "请先连接学校/机构 VPN 客户端后重试",
    }


def probe_candidate(candidate, fetcher=None, timeout=15, tun_detector=None):
    kind = classify_candidate(candidate)
    if kind == "proxy":
        return probe_proxy(candidate, fetcher=fetcher, timeout=timeout)
    if kind == "webvpn":
        return probe_vpn_portal(candidate, fetcher=fetcher, timeout=timeout)
    if kind == "tun":
        return probe_tun(tun_detector=tun_detector)
    return {
        "candidate": candidate, "kind": "unknown", "valid": False,
        "reachable": False, "status": "unknown",
        "detail": "无法识别该候选（需要代理地址、WebVPN 网址、tun 或本地文件路径）",
        "suggestion": "",
    }


def probe_candidates(candidates, fetcher=None, timeout=15, tun_detector=None):
    return [probe_candidate(c, fetcher=fetcher, timeout=timeout,
                            tun_detector=tun_detector)
            for c in candidates]


def format_report(results):
    lines = ["Paper Scraper VPN 路径探测"]
    for r in results:
        if r.get("valid"):
            tag, label = "[有效]", "可直接用于抓取"
        elif r.get("reachable"):
            tag, label = "[可达]", "可达但不能直接作为代理"
        else:
            tag, label = "[无效]", "不可用"
        line = f"{tag} {r.get('candidate', '')} — {label}：{r.get('detail', '')}"
        lines.append(line)
        if r.get("suggestion"):
            lines.append(f"      建议: {r['suggestion']}")
    usable = [r for r in results if r.get("valid")]
    lines.append("")
    if usable:
        lines.append(f"结论：找到 {len(usable)} 条有效 VPN/代理路径，优先使用："
                     f"{usable[0].get('suggestion') or usable[0].get('candidate')}")
    else:
        lines.append("结论：所有候选路径均无效。")
        lines.append("请回退到不使用 VPN 的本地原始直连：ScienceDirect 加 --network direct"
                     "（并确保未设置 HTTPS_PROXY/HTTP_PROXY）；INFORMS 清空代理环境变量后运行。")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="探测学校/机构 VPN 路径是否有效（验证循环超过 3 次后的网络升级流程）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python probe_vpn.py "http://127.0.0.1:7897"
  python probe_vpn.py "https://lib-scau-edu-cn-s.vpn.scau.edu.cn/" "http://proxy.school.edu.cn:8080"
  python probe_vpn.py "/path/to/vpn_addresses.txt"
  python probe_vpn.py --json "tun"
""",
    )
    parser.add_argument("candidates", nargs="*",
                        help="候选 VPN 地址（代理 / WebVPN 网址 / tun）或包含地址的本地文件/目录路径")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--timeout", type=int, default=15, help="单个候选探测超时秒数（默认 15）")
    args = parser.parse_args(argv)

    if not args.candidates:
        parser.print_help()
        return 2
    expanded = extract_candidates(args.candidates)
    if not expanded:
        print("[错误] 未找到可探测的 VPN 地址（请提供代理地址、WebVPN 网址、tun 或含地址的文件路径）")
        return 2
    results = probe_candidates(expanded, timeout=args.timeout)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(format_report(results))
    return 0 if any(r.get("valid") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
