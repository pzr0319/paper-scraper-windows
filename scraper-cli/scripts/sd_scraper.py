#!/usr/bin/env python
"""ScienceDirect 论文抓取工具 v2.1 — TLS指纹优先，自动降级CDP。

降级策略:
  Cookie: browser_cookie3 读磁盘（优先）→ CDP 真实 Chrome 提取（含 session）
  搜索:  curl_cffi TLS指纹（优先）→ CDP真实Chrome（被拦截时）
  PDF:   Chrome下载（策略A pdf_url直连优先）→ 主方法(CDP点击捕获URL+curl_cffi直连)
         → 浏览器内 fetch 取回真实 PDF → DevTools 拦截 → 全部失败则保留信息表格
  输出:  启动目录（默认）→ --output 指定路径（使用者指定优先级最高）
  网络:  交互终端先询问使用者（自动检测仅作默认建议）；非交互自动检测 VPN/代理（优先）→ 国内直连
  询问:  交互模式逐项询问登录状态/Cookie来源/网络/搜索条件/下载优先级/格式/下载位置/文件名

用法:
    python sd_scraper.py                                    # 交互式向导
    python sd_scraper.py -m keyword -q "machine learning"   # TLS搜索
    python sd_scraper.py -m keyword -q "ML" --download-pdfs # TLS搜索+PDF
    python sd_scraper.py -m keyword -q "ML" --output ./out  # 指定输出目录

依赖: pip install curl_cffi browser-cookie3 openpyxl websocket-client
前提: 使用机构账号在Chrome登录ScienceDirect
"""

import json
import csv
import os
import sys
import re
import time
import random
import argparse
import tempfile
import platform
import subprocess
from datetime import datetime
from urllib.parse import urlencode

from curl_cffi import requests as curl_requests

try:
    import browser_cookie3
    HAS_BROWSER_COOKIE3 = True
except ImportError:
    HAS_BROWSER_COOKIE3 = False

try:
    from openpyxl import Workbook
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

# PDF 下载方法的可选依赖（用于选择降级链起点）
try:
    import playwright  # noqa: F401
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

try:
    import websocket  # noqa: F401
    HAS_WEBSOCKET = True
except ImportError:
    HAS_WEBSOCKET = False

# CDP 降级导入（用于 curl_cffi 被 Cloudflare JS Challenge 拦截时）
try:
    from cdp_scraper import (
        cdp_search, cdp_download_pdfs, _save_csv as _cdp_save_csv,
        _detect_proxy, _detect_network_mode,
    )
    HAS_CDP = True
except ImportError:
    HAS_CDP = False

    def _detect_proxy():
        return None

    def _detect_network_mode(verbose=False):
        return None, None, None


# ── 网络模式选择（VPN/代理 优先 → 询问使用者 → 国内直连）────────────────────

_NETWORK_SELECTION = {}  # {"proxy": str|None, "label": str, "mode": "proxy"|"vpn-tun"|"direct"}


def _is_interactive_stdin():
    """判断是否处于可交互终端（TTY）。Claude 等非交互环境返回 False。

    Windows 下 NUL（< /dev/null）属于字符设备，sys.stdin.isatty() 会误报为 True；
    这里再用 GetConsoleMode 确认 stdin 是真正的控制台，避免非交互环境误入询问流程。
    """
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return False
        if platform.system() == "Windows":
            import ctypes
            import msvcrt
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
            mode = ctypes.c_ulong()
            return bool(ctypes.windll.kernel32.GetConsoleMode(
                ctypes.c_void_p(handle), ctypes.byref(mode)))
        return True
    except Exception:
        return False


def _select_network(ask=None, cli_proxy=None, cli_network=None, ask_first=False):
    """确定本次运行使用的网络方式并缓存。

    优先级：
      1. 命令行显式指定（--proxy / --network）—— 使用者已回答
      2. 交互环境（ask_first=True）→ 先询问使用者（自动检测结果只作为默认建议）
      3. 非交互环境 → 自动检测到的 VPN/代理接口（VPN 优先，最方便完成任务）
      4. 未检测到且可询问 → 询问使用者
      5. 实在没有 → 国内直连
    返回 {"proxy", "label", "mode"}。
    """
    if _NETWORK_SELECTION:
        return _NETWORK_SELECTION

    proxy, label, vpn_adapter = _detect_network_mode(verbose=False)

    def _from_choice(choice):
        if choice[0] == "proxy" and choice[1]:
            p = choice[1].strip()
            if "://" not in p:
                p = "http://" + p
            return {"proxy": p, "mode": "proxy",
                    "label": f"VPN/代理网络 — 通过 {p}（来源: 使用者确认）"}
        if choice[0] == "vpn-tun":
            return {"proxy": None, "mode": "vpn-tun",
                    "label": "VPN 虚拟网卡模式 — 使用者确认"}
        return {"proxy": None, "mode": "direct",
                "label": "国内网络直连 — 使用者确认使用国内网络"}

    if cli_proxy:
        p = cli_proxy.strip()
        if "://" not in p:
            p = "http://" + p
        result = {"proxy": p, "mode": "proxy",
                  "label": f"使用者指定 VPN/代理 — 通过 {p}"}
    elif cli_network == "direct":
        result = {"proxy": None, "mode": "direct",
                  "label": "国内网络直连 — 使用者指定不使用代理"}
    elif cli_network == "vpn":
        if proxy:
            result = {"proxy": proxy, "mode": "proxy", "label": label}
        else:
            result = {"proxy": None, "mode": "vpn-tun",
                      "label": "VPN 模式 — 使用者指定（未检测到 HTTP 代理地址，按系统 VPN 路由）"}
    elif ask is not None and ask_first:
        result = _from_choice(ask())
    elif proxy:
        result = {"proxy": proxy, "mode": "proxy", "label": label}
    elif vpn_adapter:
        result = {"proxy": None, "mode": "vpn-tun", "label": label}
    elif ask is not None:
        result = _from_choice(ask())
    else:
        result = {"proxy": None, "mode": "direct",
                  "label": "国内网络直连 — 未检测到 HTTP 代理或 VPN 虚拟网卡"}

    _NETWORK_SELECTION.update(result)
    print(f"[网络检测] {result['label']}")
    return _NETWORK_SELECTION


def _network_proxy():
    """返回本次运行选定的代理 URL（无代理时返回 None）。"""
    if not _NETWORK_SELECTION:
        _select_network()
    return _NETWORK_SELECTION.get("proxy")


def _ask_network_choice():
    """主动询问使用者使用的网络方式（自动检测结果只作为默认建议）。"""
    proxy, label, vpn_adapter = _detect_network_mode(verbose=False)
    print("\n【网络环境】")
    try:
        if proxy:
            print(f"  自动检测到：{label}")
            print("  请确认使用的网络方式：")
            print(f"    1. 使用检测到的 VPN/代理 {proxy}（默认）")
            print("    2. 使用其它 VPN/代理（输入代理地址）")
            print("    3. VPN TUN 虚拟网卡模式（无需代理地址）")
            print("    4. 国内网络直连")
            raw = input("  请选择 [1-4，默认 1]: ").strip() or "1"
            if raw == "2":
                try:
                    addr = input("  代理地址（如 http://127.0.0.1:7897）: ").strip()
                except EOFError:
                    addr = ""
                return ("proxy", addr) if addr else ("proxy", proxy)
            if raw == "3":
                return ("vpn-tun", None)
            if raw == "4":
                return ("direct", None)
            return ("proxy", proxy)
        if vpn_adapter:
            print(f"  自动检测到：{label}")
            print("  请确认使用的网络方式：")
            print("    1. 使用检测到的 VPN 虚拟网卡（默认）")
            print("    2. 使用其它 VPN/代理（输入代理地址）")
            print("    3. 国内网络直连")
            raw = input("  请选择 [1-3，默认 1]: ").strip() or "1"
            if raw == "2":
                try:
                    addr = input("  代理地址（如 http://127.0.0.1:7897）: ").strip()
                except EOFError:
                    addr = ""
                return ("proxy", addr) if addr else ("vpn-tun", None)
            if raw == "3":
                return ("direct", None)
            return ("vpn-tun", None)
        print("  自动检测：未检测到 VPN/代理接口（无代理环境变量、系统代理或 VPN 虚拟网卡）。")
        print("  请确认您的网络环境：")
        print("    1. 使用 VPN/代理（输入代理地址，如 http://127.0.0.1:7897）")
        print("    2. VPN TUN 模式（无代理地址）")
        print("    3. 国内网络直连（默认）")
        raw = input("  请选择 [1-3，默认 3]: ").strip() or "3"
        if raw == "1":
            try:
                addr = input("  代理地址（如 http://127.0.0.1:7897）: ").strip()
            except EOFError:
                addr = ""
            return ("proxy", addr) if addr else ("direct", None)
        if raw == "2":
            return ("vpn-tun", None)
        return ("direct", None)
    except EOFError:
        if proxy:
            return ("proxy", proxy)
        if vpn_adapter:
            return ("vpn-tun", None)
        return ("direct", None)


def _proxy_kwargs():
    """curl_cffi Session 的代理参数（检测/选择到代理时注入，否则直连）。"""
    proxy = _network_proxy()
    return {"proxy": proxy} if proxy else {}


# ── 响应状态辨别 ──────────────────────────────────────────────────────────────

def _classify_pdf_response(resp):
    """根据 HTTP 状态码 / 响应头 / 正文内容辨别响应是否为真实 PDF。

    返回 (is_pdf: bool, reason: str)，reason 可直接打印给使用者。
    """
    status = getattr(resp, "status_code", None)
    headers = getattr(resp, "headers", None) or {}
    try:
        ct = (headers.get("content-type", "") or "").lower()
        cf_mitigated = (headers.get("cf-mitigated", "") or "").lower()
    except Exception:
        ct = cf_mitigated = ""
    body = getattr(resp, "content", b"") or b""
    head = body[:2048].lower()
    final_url = str(getattr(resp, "url", "") or "")

    challenge_signals = (b"challenge-platform", b"verify you are human",
                         b"are you a robot", b"cf-browser-verification",
                         b"just a moment")
    if "challenge" in cf_mitigated or any(s in head for s in challenge_signals):
        return False, f"HTTP {status}：Cloudflare 风控/人机验证页（HTML），非 PDF"
    if status in (401, 403):
        return False, f"HTTP {status}：无下载权限或机构登录已过期"
    if status == 429:
        return False, "HTTP 429：请求过于频繁，被限流"
    if status is not None and status >= 400:
        return False, f"HTTP {status}：请求失败"
    if "sciencedirect.com" not in final_url and ("login" in final_url.lower()
                                                 or "carsi" in final_url.lower()
                                                 or "idp" in final_url.lower()):
        return False, f"HTTP {status}：被重定向到登录页，非 PDF"
    if body[:4] == b"%PDF" or "application/pdf" in ct:
        return True, f"HTTP {status} · PDF"
    if "text/html" in ct or head.lstrip().startswith((b"<!doctype", b"<html")):
        if any(s in head for s in (b"sign in", b"login", b"log in", b"captcha")):
            return False, f"HTTP {status}：返回登录页/人机验证页（HTML），非 PDF"
        return False, f"HTTP {status}：返回 HTML 页面，非 PDF"
    return False, f"HTTP {status}：响应不是 PDF（Content-Type: {ct[:40] or '未知'}）"


# ── 跨平台用户等待：信号文件机制 ──────────────────────────────────────────────

def _wait_for_user(prompt_lines, timeout_seconds=600):
    """等待用户确认。支持交互式（Enter）和非交互式（信号文件）两种模式。

    交互模式（stdin 是 TTY）：
        直接打印提示并等待用户按 Enter。

    非交互模式（Claude Code Bash 工具等）：
        在系统临时目录创建信号文件路径，打印创建指令，
        轮询等待用户创建该文件后继续。

    Args:
        prompt_lines: 提示信息（字符串，可含 \\n）
        timeout_seconds: 超时秒数，默认 600（10 分钟）
    """
    print(prompt_lines)

    if _is_interactive_stdin():
        # 交互模式：正常的 input()
        try:
            input()
        except EOFError:
            # stdin 是 TTY 但收到 EOF（极少见），降级到信号文件
            _wait_for_signal_file(timeout_seconds)
    else:
        # 非交互模式：信号文件
        _wait_for_signal_file(timeout_seconds)


def _wait_for_signal_file(timeout_seconds=600):
    """非交互模式下轮询等待信号文件 scraper_continue.signal 出现。"""
    signal_path = os.path.join(tempfile.gettempdir(), "scraper_continue.signal")

    # 清理旧的信号文件
    if os.path.exists(signal_path):
        try:
            os.remove(signal_path)
        except Exception:
            pass

    print(f"\n  📁 非交互模式 — 请在以下路径创建信号文件：")
    print(f"     {signal_path}")
    print(f"  💡 提示：在资源管理器地址栏粘贴上述路径 →")
    print(f"     右键 → 新建 → 文本文档 → 重命名为 scraper_continue.signal")
    print(f"  ⏳ 等待信号文件中...（最多 {timeout_seconds // 60} 分钟）")

    waited = 0
    interval = 2  # 每 2 秒检查一次
    while waited < timeout_seconds:
        if os.path.exists(signal_path):
            print("  ✅ 检测到信号文件，继续执行...")
            try:
                os.remove(signal_path)
            except Exception:
                pass
            return
        time.sleep(interval)
        waited += interval
        if waited % 30 == 0:
            remaining = (timeout_seconds - waited) // 60
            print(f"  ⏳ 已等待 {waited}s，剩余约 {remaining} 分钟...")

    print("  ⚠️  等待超时，直接继续执行...")


# ──────────────────────────────────────────────────────────────────────────────
# DevTools PDF 捕获（纯 websocket-client，无需 Playwright）
# ──────────────────────────────────────────────────────────────────────────────

def _dt_get_header(headers, name: str) -> str:
    target = name.lower()
    if isinstance(headers, dict):
        for k, v in headers.items():
            if str(k).lower() == target:
                return str(v).lower()
    elif isinstance(headers, list):
        for entry in headers:
            if isinstance(entry, dict) and str(entry.get("name", "")).lower() == target:
                return str(entry.get("value", "")).lower()
    return ""


def _dt_is_pdf_url(url: str) -> bool:
    low = (url or "").lower()
    return ".pdf" in low or "pdf.sciencedirectassets.com" in low


def _dt_is_pdf_response(response: dict) -> bool:
    mime = (response.get("mimeType") or "").lower()
    ct = _dt_get_header(response.get("headers") or {}, "content-type")
    return "pdf" in mime or "pdf" in ct or _dt_is_pdf_url(response.get("url", ""))


def _dt_is_pdf_fetch_response(url: str, status, headers) -> bool:
    if status is None or status < 200 or status >= 400:
        return False
    ct = _dt_get_header(headers, "content-type")
    return "pdf" in ct or _dt_is_pdf_url(url)


BLOCK_PAGE_SIGNALS = (
    "there was a problem providing",
    "verify you are human",
    "captcha",
    "are you a robot",
    "robot or human",
    "challenge-platform",
    "cf-browser-verification",
    "access denied",
)

# 需要人工点击验证的 CAPTCHA 类封锁（等待无效，必须人工解决）
CAPTCHA_SIGNALS = (
    "are you a robot",
    "verify you are human",
    "captcha",
    "robot or human",
    "challenge-platform",
    "cf-browser-verification",
)

# 需要使用者手动完成 / 等待自动通过的 Cloudflare 验证页特征
_CF_CHALLENGE_SIGNALS = (
    "just a moment",
    "请稍候",
    "checking your browser",
    "attention required",
    "verify you are human",
    "are you a robot",
    "robot or human",
    "challenge-platform",
    "cf-browser-verification",
    "crasolve",
)

# 在 PDF 标签页（pdf.sciencedirectassets.com）的页面上下文内读取 PDF 字节。
# 浏览器已通过 Cloudflare 验证；curl_cffi 等非浏览器请求会被再次拦到安全验证页。
_PDF_FETCH_JS = """
async () => {
  try {
    const r = await fetch(location.href, {credentials: 'include'});
    const buf = await r.arrayBuffer();
    const u8 = new Uint8Array(buf);
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
    }
    return {ok: true, status: r.status, ct: r.headers.get('content-type') || '',
            len: buf.byteLength, head: Array.from(u8.slice(0, 4)), b64: btoa(bin)};
  } catch (e) { return {ok: false, err: String(e)}; }
}
"""

# 每次页面加载前注入：隐藏 Chrome 被自动化控制的特征
# 让 Elsevier/Cloudflare 的检测脚本看不出这是受 DevTools 控制的浏览器
# 不再注入篡改 navigator/window 的隐身脚本：通过调试端口启动的真实 Chrome
# 本身没有自动化标记，覆盖 navigator.plugins/webdriver 会被 Cloudflare
# Turnstile 判定为异常环境，导致验证码不渲染或验证成功后陷入循环。
_STEALTH_JS = "/* no-op */"


def _dt_capture_pdf(ws_url: str, url: str, timeout: int = 35):
    """
    在已有 DevTools 标签页中导航到 url，通过 Network/Fetch 拦截捕获 PDF 字节。
    返回 (bytes | None, note_str)。
    note_str 以 "blocked:" 开头表示触发了反爬封锁页面。
    """
    try:
        import websocket as _ws
    except ImportError:
        return None, "websocket-client 未安装"

    import base64 as _b64

    ws = _ws.create_connection(ws_url, timeout=180, suppress_origin=True)
    ws.settimeout(1)
    msg_id = 200

    def send(method, params=None):
        nonlocal msg_id
        msg_id += 1
        ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        return msg_id

    pdf_req_ids: set = set()
    body_reqs: dict = {}        # {rpc_id: network_request_id}
    fetch_body_reqs: dict = {}  # {rpc_id: fetch_request_id}
    fetch_meta: dict = {}       # {fetch_request_id: {url}}
    evaluate_reqs: dict = {}    # {rpc_id: "block_check"}
    last_pdf_url = ""
    last_error = ""
    last_http = ""

    try:
        send("Page.enable")
        # 每次新页面加载前注入隐身 JS，隐藏自动化特征
        send("Page.addScriptToEvaluateOnNewDocument", {"source": _STEALTH_JS})
        send("Fetch.enable", {"patterns": [
            {"urlPattern": "*pdf.sciencedirectassets.com/*", "requestStage": "Response"},
            {"urlPattern": "*pdfft*", "requestStage": "Response"},
        ]})
        send("Network.enable", {
            "maxTotalBufferSize": 120 * 1024 * 1024,
            "maxResourceBufferSize": 100 * 1024 * 1024,
        })
        send("Network.setCacheDisabled", {"cacheDisabled": True})
        send("Page.navigate", {"url": url})

        deadline = time.time() + max(5, timeout)
        while time.time() < deadline:
            ws.settimeout(max(0.5, min(2.0, deadline - time.time())))
            try:
                raw = ws.recv()
            except Exception:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            method = msg.get("method")
            if method == "Fetch.requestPaused":
                p = msg.get("params", {})
                req_id = p.get("requestId")
                req_url = (p.get("request") or {}).get("url", "")
                status = p.get("responseStatusCode")
                hdrs = p.get("responseHeaders") or []
                if req_id and _dt_is_pdf_fetch_response(req_url, status, hdrs):
                    fetch_meta[req_id] = {"url": req_url}
                    bid = send("Fetch.getResponseBody", {"requestId": req_id})
                    fetch_body_reqs[bid] = req_id
                elif req_id:
                    # 状态辨别：记录非 PDF 响应的 HTTP 状态码（403/429/登录页等）
                    if status is not None and (status >= 400 or status < 200):
                        last_http = f"HTTP {status}: {req_url[:80]}"
                    send("Fetch.continueRequest", {"requestId": req_id})
            elif method == "Network.responseReceived":
                p = msg.get("params", {})
                resp = p.get("response", {})
                if _dt_is_pdf_response(resp):
                    rid = p.get("requestId")
                    if rid:
                        pdf_req_ids.add(rid)
                        last_pdf_url = resp.get("url", "") or last_pdf_url
            elif method == "Network.loadingFinished":
                rid = msg.get("params", {}).get("requestId")
                if rid in pdf_req_ids and rid not in body_reqs.values():
                    bid = send("Network.getResponseBody", {"requestId": rid})
                    body_reqs[bid] = rid
            elif method == "Network.loadingFailed":
                p = msg.get("params", {})
                rid = p.get("requestId")
                if rid in pdf_req_ids:
                    last_error = p.get("errorText") or "pdf_loading_failed"
                    pdf_req_ids.discard(rid)
            elif method == "Page.loadEventFired":
                bid = send("Runtime.evaluate", {
                    "expression": "document.body ? document.body.innerText.slice(0,2000).toLowerCase() : ''",
                    "returnByValue": True,
                })
                evaluate_reqs[bid] = "block_check"
            elif msg.get("id") in evaluate_reqs:
                evaluate_reqs.pop(msg["id"])
                if "error" not in msg:
                    text = msg.get("result", {}).get("result", {}).get("value", "") or ""
                    if any(sig in text for sig in BLOCK_PAGE_SIGNALS):
                        return None, f"blocked:{text[:120]}"
            elif msg.get("id") in fetch_body_reqs:
                req_id = fetch_body_reqs.pop(msg["id"])
                result = msg.get("result", {})
                if "error" not in msg:
                    body = result.get("body")
                    if body:
                        data = _b64.b64decode(body) if result.get("base64Encoded") else body.encode("latin-1", errors="ignore")
                        if data[:4] == b"%PDF":
                            return data, fetch_meta.get(req_id, {}).get("url") or last_pdf_url or url
                try:
                    send("Fetch.continueRequest", {"requestId": req_id})
                except Exception:
                    pass
            elif msg.get("id") in body_reqs:
                body_reqs.pop(msg["id"])
                result = msg.get("result", {})
                if "error" not in msg:
                    body = result.get("body")
                    if body:
                        data = _b64.b64decode(body) if result.get("base64Encoded") else body.encode("latin-1", errors="ignore")
                        if data[:4] == b"%PDF":
                            return data, last_pdf_url or url
    finally:
        try:
            ws.close()
        except Exception:
            pass

    return None, last_error or last_http or "network_pdf_not_captured"


# ──────────────────────────────────────────────────────────────────────────────
# 核心爬虫类
# ──────────────────────────────────────────────────────────────────────────────

_SORT_CHOICES = ("relevance", "date", "date-asc")


def _date_sort_key(article):
    """返回用于排序的日期键（优先 YYYY-MM-DD，其次 YYYY）。"""
    date = str(article.get("date") or "").strip()
    if date:
        return date
    year = str(article.get("year") or "").strip()
    return f"{year}-00-00" if year else ""


def _sort_results(results, sort_by):
    """按使用者要求的排序标准做本地确定性排序。

    - relevance: 保持平台相关度顺序
    - date: 最新优先（新 → 旧）
    - date-asc: 最早优先（旧 → 新）
    """
    if sort_by not in ("date", "date-asc"):
        return results
    reverse = sort_by == "date"
    dated = [r for r in results if _date_sort_key(r)]
    undated = [r for r in results if not _date_sort_key(r)]
    dated.sort(key=_date_sort_key, reverse=reverse)
    return dated + undated


def _reject_unsupported_sort(sort_by):
    """ScienceDirect 搜索接口不支持的排序标准：打印原因并返回 True。"""
    if sort_by == "date-asc":
        print("[错误] ScienceDirect 搜索接口不支持「最早优先」（date-asc）排序："
              "官方仅支持相关度（relevance）和最新优先（date）。"
              "请改用 --sort relevance 或 --sort date。")
        return True
    return False


class ScienceDirectScraper:
    BASE_URL = "https://www.sciencedirect.com"
    SEARCH_API = "https://www.sciencedirect.com/search/api"

    def __init__(self, cookies_file=None, use_browser_cookies=False, delay_range=(2, 5)):
        self.session = curl_requests.Session(impersonate="chrome124", **_proxy_kwargs())
        self.delay_range = delay_range
        self._search_token = None
        self._cookie_dict = {}     # 机构 cookie（来自 Chrome/文件，用于 PDF 下载）
        self._session_cookies = {} # 搜索 session cookie（来自服务器，用于搜索 API）

        if use_browser_cookies:
            self._load_browser_cookies()
        elif cookies_file:
            self._load_cookies(cookies_file)

    # ── Cookie 支持 ──────────────────────────────────────────────────────────

    def _apply_cookie_header(self):
        """把 _cookie_dict 拼成 Cookie 请求头发送（比 session.cookies 更可靠）。"""
        if self._cookie_dict:
            self.session.headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self._cookie_dict.items()
            )

    def _load_browser_cookies(self):
        """直接从本机 Chrome 读取 sciencedirect.com 的 cookie。"""
        if not HAS_BROWSER_COOKIE3:
            print("[错误] 未安装 browser-cookie3，请运行：pip install browser-cookie3")
            return
        try:
            jar = browser_cookie3.chrome(domain_name='.sciencedirect.com')
            for c in jar:
                self._cookie_dict[c.name] = c.value
            if self._cookie_dict:
                self._apply_cookie_header()
                print(f"[信息] 已从 Chrome 自动读取 {len(self._cookie_dict)} 个 cookie（机构账号模式）")
            else:
                print("[警告] Chrome 中未找到 sciencedirect.com 的 cookie，请先在 Chrome 中登录")
        except Exception as e:
            print(f"[警告] 读取 Chrome cookie 失败：{e}")
            print("       提示：macOS 可能弹出钥匙串权限请求，请点允许")

    def _load_cookies(self, cookies_file):
        """从 JSON 文件加载 cookies。"""
        if not os.path.exists(cookies_file):
            print(f"[警告] 找不到 cookies 文件: {cookies_file}，将以游客模式运行")
            return
        with open(cookies_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            for c in data:
                name = c.get("name") or c.get("Name", "")
                value = c.get("value") or c.get("Value", "")
                if name and value:
                    self._cookie_dict[name] = value
        elif isinstance(data, dict):
            self._cookie_dict.update({k: str(v) for k, v in data.items()})
        self._apply_cookie_header()
        print(f"[信息] 已加载 {len(self._cookie_dict)} 个 cookie（机构账号模式）")

    # ── 内部工具 ─────────────────────────────────────────────────────────────

    def _delay(self):
        time.sleep(random.uniform(*self.delay_range))

    def _fetch_search_token(self, params: dict):
        """
        用干净 session 访问搜索页面，获取：
        1. 服务器下发的 session cookie（EUID、csrf_token 等）
        2. searchToken（嵌入在页面 INITIAL_STATE 中）

        注意：Clearance cookie（__cf_bm 等）会保留以绕过 Cloudflare，
        但 MIAMISESSION 等机构 cookie 会被排除，让服务器建立新 session。
        机构 cookie（_cookie_dict）仅在 PDF 下载时附加。
        """
        url = self.BASE_URL + "/search?" + urlencode(params)

        # 构建初始请求的 Cookie：只保留 Cloudflare 绕过 Cookie
        init_cookie = ""
        cf_keys = ["__cf_bm", "cf_clearance", "OptanonAlertBoxClosed", "OptanonConsent"]
        if self._cookie_dict:
            cf_parts = []
            for k in cf_keys:
                if k in self._cookie_dict:
                    cf_parts.append(f"{k}={self._cookie_dict[k]}")
            init_cookie = "; ".join(cf_parts)

        try:
            resp = self.session.get(url, timeout=25,
                                    headers={"Cookie": init_cookie} if init_cookie else {})
            if resp.status_code != 200:
                low = (resp.text or "")[:2048].lower()
                cf_signals = ("challenge-platform", "verify you are human",
                              "just a moment", "are you a robot", "cf-browser-verification")
                if "challenge" in str(resp.headers).lower() or any(s in low for s in cf_signals):
                    print(f"  [警告] 搜索页面被 Cloudflare 风控/人机验证拦截（HTTP {resp.status_code}）→ 稍后将降级到 CDP 搜索")
                else:
                    print(f"  [警告] 获取搜索页面失败 HTTP {resp.status_code}")
                return None

            # 收集服务器下发的 cookie
            self._session_cookies = {}
            for k, v in resp.headers.items():
                if k.lower() == "set-cookie":
                    part = v.split(";")[0]
                    if "=" in part:
                        name, val = part.split("=", 1)
                        self._session_cookies[name.strip()] = val.strip()
            # 更新请求头：只用 session cookie（干净）
            self.session.headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self._session_cookies.items()
            )

            m = re.search(r'"searchToken":"([^"]+)"', resp.text)
            if m:
                self._search_token = m.group(1)
                return self._search_token
            else:
                low = (resp.text or "")[:2048].lower()
                if any(s in low for s in ("challenge-platform", "verify you are human",
                                          "just a moment", "cf-browser-verification")):
                    print("  [警告] 搜索页面返回 Cloudflare 风控页（无 searchToken）→ 稍后将降级到 CDP 搜索")
                else:
                    print("  [警告] 页面中未找到 searchToken（HTTP 200 但非预期页面）")
                return None
        except Exception as e:
            print(f"  [网络错误] {e}")
            return None

    def _search(self, params: dict, max_count: int = 100):
        """
        两步搜索流程：
        Step 1: 访问搜索页 HTML → 获取 csrf_token cookie + searchToken
        Step 2: 用 token 调 /search/api 获取 JSON 数据，支持分页
        """
        results = []
        offset = 0
        per_page = 25
        total_known = None

        # 拒绝平台接口不支持的排序标准（明确告知原因，不静默替换）
        if _reject_unsupported_sort(params.get("sortBy", "relevance")):
            return results

        # Step 1: 获取 token（只需首次）
        token_params = {k: v for k, v in params.items()}
        token_params["offset"] = 0
        token_params["show"] = per_page
        token = self._fetch_search_token(token_params)
        if not token:
            print("  [错误] 无法获取搜索凭证，请检查网络或 cookie")
            return results

        self._delay()

        # Step 2: 分页调用 API
        _token_retries = 0
        while len(results) < max_count:
            api_params = {k: v for k, v in params.items()}
            api_params["offset"] = offset
            api_params["show"] = per_page
            api_params["t"] = token
            api_params["hostname"] = "www.sciencedirect.com"

            api_url = self.SEARCH_API + "?" + urlencode(api_params)

            try:
                resp = self.session.get(
                    api_url,
                    timeout=20,
                    headers={
                        "Accept": "application/json, text/javascript, */*; q=0.01",
                        "Referer": self.BASE_URL + "/search?" + urlencode(params),
                        "X-Requested-With": "XMLHttpRequest",
                    },
                )
                if resp.status_code == 401:
                    if _token_retries >= 2:
                        print("  [错误] Token 多次刷新后仍无效，停止")
                        break
                    _token_retries += 1
                    wait = 5 * _token_retries
                    print(f"  [信息] Token 失效，等待 {wait}s 后重新获取...")
                    time.sleep(wait)
                    token_params["offset"] = offset
                    token = self._fetch_search_token(token_params)
                    if not token:
                        print("  [错误] 无法刷新 Token")
                        break
                    continue
                if resp.status_code == 429:
                    print("  [限速] 请求过于频繁，等待 30s...")
                    time.sleep(30)
                    continue
                if resp.status_code != 200:
                    print(f"  [HTTP {resp.status_code}] API 请求失败")
                    break
                _token_retries = 0  # 成功后重置
                data = resp.json()
            except json.JSONDecodeError:
                print("  [错误] 返回内容不是 JSON，可能遭遇反爬")
                break
            except Exception as e:
                print(f"  [网络错误] {e}")
                break

            items = data.get("searchResults", [])
            if total_known is None:
                total_known = int(data.get("resultsFound", data.get("totalResults", 0)))
                actual_max = min(max_count, total_known) if total_known else max_count
                if total_known:
                    print(f"  共找到 {total_known} 篇，计划抓取 {actual_max} 篇")
                else:
                    print(f"  本页返回 {len(items)} 篇")

            if not items:
                if total_known == 0:
                    print("  没有匹配的结果")
                else:
                    print("  没有更多结果了")
                break

            for item in items:
                if len(results) >= max_count:
                    break
                article = self._parse_article(item)
                results.append(article)
                idx = len(results)
                actual_max = min(max_count, total_known or max_count)
                title_preview = (article["title"] or "（无标题）")[:60]
                print(f"  [{idx}/{actual_max}] {title_preview}")

            offset += per_page
            if total_known and offset >= total_known:
                break
            if len(results) >= max_count:
                break

            self._delay()

        return _sort_results(results, params.get("sortBy", "relevance"))

    def _parse_article(self, item: dict) -> dict:
        """解析单条搜索结果。"""
        authors_raw = item.get("authors", [])
        if isinstance(authors_raw, list):
            names = []
            for a in authors_raw:
                if isinstance(a, dict):
                    name = a.get("name", "")
                    if not name:
                        name = f"{a.get('givenName', '')} {a.get('surname', '')}".strip()
                    if name:
                        names.append(name)
                elif isinstance(a, str):
                    names.append(a)
            authors_str = "; ".join(names)
        elif isinstance(authors_raw, dict):
            author_list = authors_raw.get("authorList", [])
            authors_str = "; ".join(
                f"{a.get('givenName', '')} {a.get('surname', '')}".strip()
                for a in author_list
            )
        else:
            authors_str = ""

        doi = item.get("doi") or item.get("prism:doi", "")
        link = item.get("link", "")
        if not link:
            link = f"https://doi.org/{doi}" if doi else ""
        elif not link.startswith("http"):
            link = self.BASE_URL + link

        # 日期：API 返回 sortDate（ISO 格式）或 publicationDateDisplay
        sort_date = item.get("sortDate", "")
        date_str = sort_date[:10] if sort_date else ""   # 取 YYYY-MM-DD
        year = date_str[:4] if date_str else ""

        # 卷号：volumeIssue 如 "Volume 414"
        volume_issue = item.get("volumeIssue", "")
        volume = volume_issue.replace("Volume ", "").strip() if volume_issue else ""

        # PDF 下载链接（需机构权限）
        pdf_info = item.get("pdf", {}) or {}
        pdf_link = pdf_info.get("downloadLink", "")
        if pdf_link and not pdf_link.startswith("http"):
            pdf_link = self.BASE_URL + pdf_link
        pii = item.get("pii", "")

        # 期刊名去掉 HTML 标签
        journal_raw = item.get("sourceTitle", "") or item.get("publicationName", "")
        journal_name = re.sub(r"<[^>]+>", "", journal_raw)

        return {
            "title":        item.get("title", ""),
            "authors":      authors_str,
            "journal":      journal_name,
            "volume":       volume,
            "issue":        item.get("issue", ""),
            "year":         year,
            "date":         date_str,
            "doi":          doi,
            "abstract":     item.get("abstract", ""),
            "article_type": item.get("articleType", ""),
            "open_access":  bool(item.get("openAccess") or item.get("openArchive")),
            "url":          link,
            "pdf_url":      pdf_link,
            "pii":          pii,
        }

    # ── 搜索模式 ─────────────────────────────────────────────────────────────

    def search_by_keyword(self, query, count=100, sort_by="relevance",
                          date_range=None, article_type=None):
        """按关键词搜索（支持布尔运算符 AND / OR / NOT）。"""
        print(f"\n[关键词搜索]  关键词: {query}")
        params = {"qs": query, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        if article_type:
            params["articleTypes"] = article_type
        return self._search(params, max_count=count)

    def search_by_journal(self, journal_name, count=100, sort_by="date",
                          date_range=None):
        """按期刊名称浏览。"""
        print(f"\n[期刊浏览]  期刊: {journal_name}")
        params = {"pub": journal_name, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_by_journal_keyword(self, journal_name, query, count=100,
                                  sort_by="relevance", date_range=None):
        """在指定期刊内按关键词搜索。"""
        print(f"\n[期刊+关键词]  期刊: {journal_name}  关键词: {query}")
        params = {"pub": journal_name, "qs": query, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_by_author(self, author_name, count=100, sort_by="date"):
        """按作者姓名搜索。"""
        print(f"\n[作者搜索]  作者: {author_name}")
        params = {"au": author_name, "sortBy": sort_by}
        return self._search(params, max_count=count)

    def search_by_issn(self, issn, count=100, sort_by="date", date_range=None):
        """按期刊 ISSN 搜索。"""
        print(f"\n[ISSN 搜索]  ISSN: {issn}")
        params = {"issn": issn, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_advanced(self, query=None, journal=None, author=None,
                        issn=None, date_range=None, article_type=None,
                        open_access_only=False, count=100, sort_by="relevance"):
        """高级搜索：组合多个条件。"""
        print("\n[高级搜索]")
        params = {"sortBy": sort_by}
        if query:
            params["qs"] = query;       print(f"  关键词:   {query}")
        if journal:
            params["pub"] = journal;    print(f"  期刊:     {journal}")
        if author:
            params["au"] = author;      print(f"  作者:     {author}")
        if issn:
            params["issn"] = issn;      print(f"  ISSN:     {issn}")
        if date_range:
            params["date"] = date_range; print(f"  时间范围: {date_range}")
        if article_type:
            params["articleTypes"] = article_type; print(f"  文章类型: {article_type}")
        if open_access_only:
            params["openAccess"] = "true"; print("  仅开放获取: 是")
        return self._search(params, max_count=count)

    # ── 保存结果 ─────────────────────────────────────────────────────────────

    FIELDS = ["title", "authors", "journal", "volume", "issue",
              "year", "date", "doi", "abstract", "article_type",
              "open_access", "url", "pdf_url", "pii"]

    def save_to_csv(self, results, filename, output_dir):
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=self.FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(results)
        print(f"\n[CSV] 已保存 → {path}  （共 {len(results)} 篇）")
        return path

    def save_to_json(self, results, filename, output_dir):
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"[JSON] 已保存 → {path}  （共 {len(results)} 篇）")
        return path

    def save_to_xlsx(self, results, filename, output_dir):
        if not HAS_OPENPYXL:
            print("[警告] 未安装 openpyxl，回退保存为 CSV")
            csv_name = os.path.splitext(filename)[0] + ".csv"
            return self.save_to_csv(results, csv_name, output_dir)

        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)
        wb = Workbook()
        ws = wb.active
        ws.title = "papers"
        ws.append(self.FIELDS)
        for item in results:
            ws.append([item.get(field, "") for field in self.FIELDS])
        wb.save(path)
        print(f"[XLSX] 已保存 → {path}  （共 {len(results)} 篇）")
        return path

    @staticmethod
    def _make_pdf_filename(idx, article):
        """生成 PDF 文件名：{序号}_{第一作者姓}_{年份}_{标题截断}.pdf"""
        authors = article.get("authors", "")
        first_author = (authors.split(";")[0].strip().split()[-1]
                        if authors else "Unknown")
        year = article.get("year", "")
        safe_title = re.sub(r'[\\/*?:"<>|]', "", article.get("title", ""))[:60].strip()
        return f"{idx:03d}_{first_author}_{year}_{safe_title}.pdf"

    # ── PDF 下载（直连，无 CDP）────────────────────────────────────────────────

    def _get_cookies_via_cdp(self, ctx):
        """从 CDP Chrome 上下文提取所有相关 Cookie（含 session cookies）。"""
        try:
            all_c = ctx.cookies([
                "https://www.sciencedirect.com",
                "https://www.sciencedirectassets.com",
                "https://pdf.sciencedirectassets.com",
                "https://www.elsevier.com",
            ])
            d = {c["name"]: c["value"] for c in all_c}
            h = "; ".join(f"{k}={v}" for k, v in d.items())
            return d, h
        except Exception:
            return {}, ""

    def _get_cookies_via_browser_cookie3(self):
        """从磁盘 Chrome Cookies 文件读取持久化 Cookie（备用，缺少 session cookies）。"""
        if not HAS_BROWSER_COOKIE3:
            return {}, ""
        try:
            all_cookies = {}
            for domain in (".sciencedirect.com", ".elsevier.com", ".sciencedirectassets.com"):
                jar = browser_cookie3.chrome(domain_name=domain)
                for c in jar:
                    all_cookies[c.name] = c.value
            h = "; ".join(f"{k}={v}" for k, v in all_cookies.items())
            return all_cookies, h
        except Exception as e:
            print(f"  [警告] 读取 Chrome Cookie 失败：{e}")
            return {}, ""

    def _fetch_pdf_link_from_article(self, pii, cookie_header, session):
        """
        用 curl_cffi 访问文章页 HTML，提取 View PDF 按钮的 href（含 md5/pid）。
        返回完整 URL 或 None。
        """
        url = f"{self.BASE_URL}/science/article/pii/{pii}"
        try:
            resp = session.get(
                url,
                headers={
                    "Cookie": cookie_header,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/146.0.0.0 Safari/537.36"
                    ),
                    "Accept": (
                        "text/html,application/xhtml+xml,application/xml;"
                        "q=0.9,image/avif,image/webp,*/*;q=0.8"
                    ),
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    "sec-fetch-dest": "document",
                    "sec-fetch-mode": "navigate",
                    "sec-fetch-site": "none",
                    "sec-fetch-user": "?1",
                    "upgrade-insecure-requests": "1",
                },
                allow_redirects=True,
                timeout=25,
            )
            if resp.status_code != 200 or "pdfft" not in resp.text:
                return None
            m = re.search(
                r'href="(/science/article/pii/[^"]*pdfft[^"]*md5[^"]+)"',
                resp.text
            )
            if m:
                return self.BASE_URL + m.group(1).replace("&amp;", "&")
            return None
        except Exception:
            return None

    def _ensure_cookies_with_cdp(self):
        """
        用 CDP Chrome 访问 ScienceDirect 主页，获取包含 session cookies 的完整 Cookie。
        返回 (cookie_header_str, needs_login)。
        若 CDP 不可用，退回到 browser_cookie3。
        成功时把 Cookie 写入 self._cookie_dict 并应用到搜索 session。
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            d, h = self._get_cookies_via_browser_cookie3()
            if d:
                self._cookie_dict.update(d)
                self._apply_cookie_header()
            return h, False

        if not self._is_chrome_debug_ready():
            print("  调试端口未就绪，尝试启动 Chrome…")
            self._launch_chrome_with_debug()

        if not self._is_chrome_debug_ready():
            print("  [警告] 无法启动调试 Chrome，使用磁盘 Cookie（可能缺少 session 信息）")
            d, h = self._get_cookies_via_browser_cookie3()
            if d:
                self._cookie_dict.update(d)
                self._apply_cookie_header()
            return h, False

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(
                f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
            )
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()

            # 只打开一个页面完成 Cloudflare 人机验证与权限检查。
            # 不要同时开两个 ScienceDirect 页面：并发的人机验证会互相覆盖
            # clearance cookie，导致「验证成功」后仍一直停留在请稍候…循环。
            needs_login = not self._check_sd_access(ctx)

            d, cookie_header = self._get_cookies_via_cdp(ctx)
            if d:
                self._cookie_dict.update(d)
                self._apply_cookie_header()
            return cookie_header, needs_login

    def download_pdfs(self, results, output_dir):
        """
        【主要下载方法】全自动 PDF 下载，无需手动点击机器人验证。

        工作原理（已验证可行）
        ---------------------
        Cloudflare 的机器人验证分两层：

        ① /pdfft 端点：无论 curl_cffi 还是 CDP 直接 GET，均会触发 JS 验证
          → 绕不过去，不能直接用 HTTP 请求这个 URL

        ② pdf.sciencedirectassets.com：真正的 PDF 文件服务器，无 JS 验证
          → curl_cffi 可以直接下载 ✓

        所以正确姿势：
          步骤 1  CDP 控制 Chrome（加了 --disable-blink-features=AutomationControlled）
                  加载文章页面 — 这一步正常，无机器人验证
          步骤 2  CDP 模拟点击 "View PDF" 按钮
                  Chrome 内部打开弹窗并导航到 sciencedirectassets.com
                  — 浏览器内部点击导航不同于 CDP 直接 GET，Cloudflare 不拦截
          步骤 3  捕获弹窗的 sciencedirectassets.com URL，立即关闭弹窗
          步骤 4  curl_cffi 直接 GET 这个 URL → 下载 PDF ✓

        全程 PDF 数据通过 HTTP 直接传输，Chrome 仅用于"获取真实下载 URL"，
        不触发任何机器人验证。

        前提
        ----
        Chrome 已通过机构账号（CARSI/深技大）登录 ScienceDirect。
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("[错误] 需要 playwright：pip install playwright && playwright install chromium")
            return

        pdf_dir = os.path.join(output_dir, "pdfs")
        os.makedirs(pdf_dir, exist_ok=True)
        total = len(results)
        success = skip = fail = existing = 0

        print(f"\n[PDF 下载]  共 {total} 篇，保存至 {pdf_dir}")

        # ── 启动 / 连接调试 Chrome ────────────────────────────────────────
        if not self._is_chrome_debug_ready():
            print("  自动启动调试 Chrome…")
            self._launch_chrome_with_debug()
            if not self._is_chrome_debug_ready():
                log_path = os.path.join(tempfile.gettempdir(), "chrome_debug.log")
                print(f"[错误] Chrome 调试端口无法启动，查看：{log_path}")
                return

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(
                f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
            )
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            print("  已连接 Chrome ✓")

            # 访问主页，让 Cloudflare 验证真实浏览器（自动通过，无需人工操作）
            setup_page = ctx.new_page()
            setup_page.add_init_script(self._STEALTH_SCRIPT)
            try:
                setup_page.goto(self.BASE_URL, timeout=20000, wait_until="domcontentloaded")
                time.sleep(2)
            except Exception:
                pass
            setup_page.close()

            # 检查机构访问权限
            test_pii = next((a["pii"] for a in results if a.get("pii")), None)
            if not self._check_sd_access(ctx, test_pii):
                self._wait_for_login(ctx, test_pii)
                if not self._check_sd_access(ctx, test_pii):
                    print("[警告] 仍未检测到机构权限，将尝试继续（部分可能失败）")
                else:
                    print("  机构访问权限确认 ✓")
            else:
                print("  机构访问权限确认 ✓")

            # 提取 cookies，用于 curl_cffi 最终下载
            _, cookie_header = self._get_cookies_via_cdp(ctx)
            dl_session = curl_requests.Session(impersonate="chrome124", **_proxy_kwargs())
            _DL_HEADERS = {
                "Cookie": cookie_header,
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/146.0.0.0 Safari/537.36"
                ),
                "Accept": "application/pdf,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "sec-fetch-dest": "document",
                "sec-fetch-mode": "navigate",
                "sec-fetch-site": "cross-site",
            }

            print(f"\n  开始下载 {total} 篇 PDF…\n")

            for idx, article in enumerate(results, 1):
                pii = article.get("pii", "")
                title_short = article.get("title", "")[:55]

                if not pii:
                    print(f"  [{idx}/{total}] 跳过（无 PII）: {title_short}")
                    skip += 1
                    continue

                filename = self._make_pdf_filename(idx, article)
                filepath = os.path.join(pdf_dir, filename)

                if os.path.exists(filepath):
                    print(f"  [{idx}/{total}] 已存在，跳过: {filename}")
                    existing += 1
                    continue

                article_url = f"{self.BASE_URL}/science/article/pii/{pii}"

                # 步骤 1+2+3：CDP 加载文章页 → 点击 View PDF → 在 PDF 标签页内取回真实字节
                page = ctx.new_page()
                pdf_bytes = None
                pdf_note = ""
                try:
                    page.add_init_script(self._STEALTH_SCRIPT)
                    ok, reason = self._open_article_for_pdf(page, article_url)
                    if not ok:
                        print(f"  [{idx}/{total}] ✗ {reason}: {title_short[:35]}")
                        fail += 1
                        page.close()
                        continue

                    pdf_bytes, pdf_note = self._download_pdf_via_browser(page, ctx)
                    page.close()

                except Exception as e:
                    print(f"  [{idx}/{total}] ✗ 页面加载失败: {title_short[:35]}  ({e})")
                    fail += 1
                    try:
                        page.close()
                    except Exception:
                        pass
                    if idx < total:
                        time.sleep(random.uniform(5, 10))
                    continue

                if not pdf_bytes:
                    print(f"  [{idx}/{total}] ✗ 未能获取 PDF: {title_short[:40]}  ({pdf_note})")
                    fail += 1
                    if idx < total:
                        time.sleep(random.uniform(5, 10))
                    continue

                with open(filepath, "wb") as f:
                    f.write(pdf_bytes)
                size_kb = len(pdf_bytes) // 1024
                print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)  [浏览器内获取]")
                success += 1

                if idx < total:
                    time.sleep(random.uniform(5, 10))

        print(f"\n[完成] 成功: {success}  已存在: {existing}  失败: {fail}  跳过: {skip}")
        return success + existing

    # ── DevTools PDF 下载（主要方法，无需 Playwright）────────────────────────

    def download_pdfs_devtools(self, results, output_dir, debug_port=9222):
        """
        通过 Chrome DevTools Protocol 下载 PDF（纯 websocket-client，无需 Playwright）。

        工作原理：
        1. 连接已运行的 Chrome 调试实例（端口 9222）
        2. 逐篇在新标签页打开 pdfft URL
        3. 通过 Network/Fetch DevTools 事件拦截 PDF 响应字节
        4. 直接写盘，无 Save 对话框、无 Playwright 依赖

        前提：Chrome 已通过机构账号（CARSI/深技大）登录 ScienceDirect。
        """
        try:
            import websocket
        except ImportError:
            print("[错误] 需要 websocket-client：pip install websocket-client")
            return

        from urllib.request import Request as _Req, urlopen as _urlopen
        from urllib.parse import quote as _quote

        pdf_dir = os.path.join(output_dir, "pdfs")
        os.makedirs(pdf_dir, exist_ok=True)
        total = len(results)
        success = skip = fail = existing = 0

        print(f"\n[DevTools PDF 下载]  共 {total} 篇，保存至 {pdf_dir}")

        # 启动 / 连接 Chrome
        chrome_was_fresh = not self._is_chrome_debug_ready()
        if chrome_was_fresh:
            print("  调试端口未就绪，自动启动 Chrome...")
            self._launch_chrome_with_debug()
            if not self._is_chrome_debug_ready():
                print("[错误] Chrome 调试端口仍不可用，PDF 下载中止")
                return
        else:
            print("  已检测到 Chrome 调试端口 ✓")

        base_url = f"http://127.0.0.1:{debug_port}"

        def open_tab(url):
            req = _Req(f"{base_url}/json/new?{_quote(url, safe=':/?&=%')}", method="PUT")
            with _urlopen(req, timeout=20) as r:
                return json.loads(r.read())

        def close_tab(page_id):
            try:
                _urlopen(_Req(f"{base_url}/json/close/{page_id}"), timeout=10)
            except Exception:
                pass

        def _prompt_login():
            print("\n" + "=" * 60)
            print("  请在弹出的 Chrome 窗口中完成机构账号登录：")
            print("  1. 打开任意一篇 ScienceDirect 文章")
            print("  2. 点击「View PDF」→ 用学校账号（CARSI/SZTU）登录")
            print("  3. 确认 PDF 能正常显示（看到 PDF 内容，不是登录页）")
            print("  4. 完成后回到此终端，按 Enter 继续")
            print("=" * 60)
            _wait_for_user(
                "  >>> 请在 Chrome 中完成机构账号登录后，按 Enter 继续\n"
                "  >>> 非交互模式下请在 %TEMP% 下创建 scraper_continue.signal 文件"
            )

        # ── 权限检查：导航到真实 pdfft URL，判断落地域名 ──────────────────────
        # 文章页面未登录也显示 sciencedirect.com，所以不能用文章页面判断。
        # pdfft URL 在有权限时重定向到 pdf.sciencedirectassets.com（S3 PDF），
        # 没有权限时重定向到登录页或停留在 sciencedirect.com 文章页。
        def _check_institutional_access(pii: str) -> bool:
            """返回 True 表示有机构下载权限。"""
            test_pdf_url = f"{self.BASE_URL}/science/article/pii/{pii}/pdfft"
            tab = None
            try:
                tab = open_tab(test_pdf_url)
                time.sleep(10)  # 等待所有重定向完成
                ws = websocket.create_connection(
                    tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
                ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                    "params": {"expression": "location.href", "returnByValue": True}}))
                final_url = ""
                for _ in range(15):
                    msg = json.loads(ws.recv())
                    if msg.get("id") == 1:
                        final_url = msg.get("result", {}).get("result", {}).get("value", "")
                        break
                ws.close()
                # 有权限 → 落到 PDF 资产服务器或 reader 页面
                return "sciencedirectassets.com" in final_url or "pdf" in final_url.lower()
            except Exception as e:
                print(f"  [警告] 权限检查异常: {e}")
                return False
            finally:
                if tab:
                    close_tab(tab["id"])

        test_pii = next((a["pii"] for a in results if a.get("pii")), None)

        if chrome_was_fresh:
            # Chrome 刚启动，用本机 Cookie 克隆，未必有机构登录状态
            _prompt_login()

        if test_pii:
            print("  检查机构访问权限（导航至 PDF URL）...")
            has_access = _check_institutional_access(test_pii)
            if has_access:
                print("  机构访问权限确认 ✓")
            else:
                print("  未检测到机构下载权限。")
                _prompt_login()
                # 登录后再检查一次
                print("  重新检查权限...")
                if _check_institutional_access(test_pii):
                    print("  机构访问权限确认 ✓")
                else:
                    print("  [警告] 仍未检测到权限，将继续尝试下载（可能全部失败）")

        print()

        INTER_MIN         = 12   # 常规篇间间隔（秒）
        INTER_MAX         = 22
        SESSION_BREAK_N   = 8    # 每 N 篇主动歇一次（预防封锁）
        SESSION_BREAK_T   = 150  # 歇息时长（秒）
        BLOCK_WAIT_1      = 270  # 第一次被封：等 4.5 分钟
        BLOCK_WAIT_2      = 420  # 仍被封：再等 7 分钟

        # ── 持久标签页（整个下载会话共用一个 tab，减少 tab 开关频率）──────────
        p_tab = open_tab("about:blank")

        def _tab_navigate(url, wait=5.0):
            """在持久标签页内导航到 url，等待页面加载，不抛异常。"""
            try:
                ws2 = websocket.create_connection(
                    p_tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
                ws2.settimeout(2)
                mid = [0]

                def _s(method, params=None):
                    mid[0] += 1
                    ws2.send(json.dumps({"id": mid[0], "method": method,
                                        "params": params or {}}))

                _s("Page.enable")
                _s("Page.addScriptToEvaluateOnNewDocument", {"source": _STEALTH_JS})
                _s("Page.navigate", {"url": url})
                deadline2 = time.time() + wait + 10
                while time.time() < deadline2:
                    try:
                        msg = json.loads(ws2.recv())
                        if msg.get("method") == "Page.loadEventFired":
                            break
                    except Exception:
                        pass
                ws2.close()
            except Exception:
                pass
            time.sleep(wait)

        def _ensure_tab():
            """若持久 tab 的 DevTools 连接已失效，重建它。"""
            nonlocal p_tab
            try:
                ws_test = websocket.create_connection(
                    p_tab["webSocketDebuggerUrl"], timeout=5, suppress_origin=True)
                ws_test.close()
            except Exception:
                try:
                    close_tab(p_tab["id"])
                except Exception:
                    pass
                p_tab = open_tab("about:blank")
                time.sleep(1)

        def _fetch_one(pii, pdf_url):
            """
            在持久 tab 里先导航文章页（建立 Cookie 上下文），
            再拦截 pdfft PDF 字节。返回 (bytes|None, note)。
            """
            _ensure_tab()
            article_url = f"{self.BASE_URL}/science/article/pii/{pii}"
            _tab_navigate(article_url, wait=random.uniform(4, 6))
            try:
                return _dt_capture_pdf(p_tab["webSocketDebuggerUrl"], pdf_url, timeout=45)
            except Exception as exc:
                return None, str(exc)

        downloads_since_break = 0

        try:
            for idx, article in enumerate(results, 1):
                pii = article.get("pii", "")
                title_short = (article.get("title") or "")[:55]

                if not pii:
                    print(f"  [{idx}/{total}] 跳过（无 PII）: {title_short}")
                    skip += 1
                    continue

                filename = self._make_pdf_filename(idx, article)
                filepath = os.path.join(pdf_dir, filename)

                if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                    print(f"  [{idx}/{total}] 已存在，跳过: {filename}")
                    existing += 1
                    continue

                pdf_url = article.get("pdf_url") or ""
                if not pdf_url or "pdfft" not in pdf_url:
                    pdf_url = f"{self.BASE_URL}/science/article/pii/{pii}/pdfft"

                pdf_bytes, note = _fetch_one(pii, pdf_url)

                # 封锁处理：区分「速率限制」和「CAPTCHA」
                if pdf_bytes is None and str(note).startswith("blocked:"):
                    note_low = str(note).lower()
                    is_captcha = any(s in note_low for s in CAPTCHA_SIGNALS)

                    if is_captcha:
                        # CAPTCHA：等待无效，必须人工在 Chrome 里点一次验证
                        # 点完后整个会话恢复，后续篇目无需再次干预
                        print(f"\n  🔒 [{idx}/{total}] Elsevier 要求人机验证（CAPTCHA）")
                        print("  ─────────────────────────────────────────────")
                        print("  请切换到 Chrome 窗口，完成人机验证：")
                        print("  · 勾选「I'm not a robot」或完成图片验证")
                        print("  · 验证通过后，回到此终端按 Enter 继续")
                        print("  ─────────────────────────────────────────────")
                        _wait_for_user(
                            "  >>> 请在 Chrome 中完成人机验证后继续\n"
                            "  >>> 非交互模式下请在 %TEMP% 下创建 scraper_continue.signal 文件"
                        )
                        pdf_bytes, note = _fetch_one(pii, pdf_url)
                    else:
                        # 速率限制：自动等待后重试（无需人工）
                        print(f"  [{idx}/{total}] ⏳ 速率限制，等 {BLOCK_WAIT_1}s（约 {BLOCK_WAIT_1//60} 分钟）后自动重试...")
                        _tab_navigate("about:blank", wait=2)
                        time.sleep(BLOCK_WAIT_1)
                        pdf_bytes, note = _fetch_one(pii, pdf_url)

                        if pdf_bytes is None and str(note).startswith("blocked:"):
                            print(f"  [{idx}/{total}] ⏳ 仍被限速，再等 {BLOCK_WAIT_2}s（约 {BLOCK_WAIT_2//60} 分钟）...")
                            _tab_navigate("about:blank", wait=2)
                            time.sleep(BLOCK_WAIT_2)
                            pdf_bytes, note = _fetch_one(pii, pdf_url)

                if pdf_bytes and pdf_bytes[:4] == b"%PDF":
                    with open(filepath, "wb") as f:
                        f.write(pdf_bytes)
                    size_kb = len(pdf_bytes) // 1024
                    print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)")
                    success += 1
                    downloads_since_break += 1
                else:
                    is_blocked = str(note).startswith("blocked:")
                    tag = "被封锁" if is_blocked else "未捕获PDF"
                    print(f"  [{idx}/{total}] ✗ {tag}: {title_short[:40]}  ({str(note)[:80]})")
                    fail += 1

                if idx < total:
                    # 每 SESSION_BREAK_N 篇成功后主动歇息，避免触发封锁
                    if downloads_since_break >= SESSION_BREAK_N:
                        print(f"  [节流] 已连续下载 {downloads_since_break} 篇，主动歇息 {SESSION_BREAK_T}s ...")
                        _tab_navigate("about:blank", wait=2)
                        time.sleep(SESSION_BREAK_T)
                        downloads_since_break = 0
                    else:
                        time.sleep(random.uniform(INTER_MIN, INTER_MAX))
        finally:
            close_tab(p_tab["id"])

        print(f"\n[完成] 成功: {success}  已存在: {existing}  失败: {fail}  跳过: {skip}")
        return success + existing

    # ── Chrome CDP（保留为备用，调试用）──────────────────────────────────────

    if platform.system() == "Windows":
        CHROME_BIN = "C:/Program Files/Google/Chrome/Application/chrome.exe"
    else:
        CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    CHROME_DBG_PROFILE = os.path.join(tempfile.gettempdir(), "chrome_dbg_profile")
    CHROME_DBG_PORT = 9222

    def _is_chrome_debug_ready(self):
        """检查 Chrome 调试端口是否已就绪。"""
        import urllib.request
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{self.CHROME_DBG_PORT}/json/version", timeout=2)
            return True
        except Exception:
            return False

    def _launch_chrome_with_debug(self):
        """
        自动以调试模式启动 Chrome：
        1. 把默认 Profile 的关键浏览器状态复制到临时目录
        2. 用 --user-data-dir + --remote-debugging-port 启动 Chrome
        3. 最多等待 40s，直到调试端口就绪
        返回 Popen 对象，失败返回 None
        """
        import subprocess

        _prepare_debug_profile(self.CHROME_DBG_PROFILE)

        cmd = [
            self.CHROME_BIN,
            f"--remote-debugging-port={self.CHROME_DBG_PORT}",
            f"--remote-allow-origins=http://127.0.0.1:{self.CHROME_DBG_PORT}",
            f"--user-data-dir={self.CHROME_DBG_PROFILE}",
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        proxy = _network_proxy()
        if proxy:
            cmd.append(f"--proxy-server={proxy}")

        log_path = os.path.join(tempfile.gettempdir(), "chrome_debug.log")
        proc = None
        try:
            with open(log_path, "w") as log_f:
                proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT)
            print(f"  Chrome 已启动 (PID {proc.pid})，等待调试端口就绪...")
        except FileNotFoundError:
            print(f"  [错误] 找不到 Chrome：{self.CHROME_BIN}")
            return None

        # 最多等待 40 秒
        for i in range(40):
            time.sleep(1)
            if self._is_chrome_debug_ready():
                print(f"  Chrome 调试端口已就绪 ({i+1}s) ✓")
                return proc
            if (i + 1) % 5 == 0:
                print(f"  等待 Chrome 启动... ({i+1}s)")

        print(f"  [警告] Chrome 40s 内未就绪，查看日志：{log_path}")
        return None

    def open_chrome_for_login(self, target_url=None, keep_page_open=True):
        """
        从终端打开一个带远程调试端口的真实 Chrome，供用户手动完成机构登录。
        """
        target_url = target_url or self.BASE_URL
        if not self._is_chrome_debug_ready():
            print("  正在启动调试 Chrome…")
            self._launch_chrome_with_debug()

        if not self._is_chrome_debug_ready():
            log_path = os.path.join(tempfile.gettempdir(), "chrome_debug.log")
            print(f"\n[错误] Chrome 调试端口不可用，请查看：{log_path}")
            return False

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("[错误] 需要 playwright：pip install playwright")
            return False

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(
                f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
            )
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.new_page()
            page.add_init_script(self._STEALTH_SCRIPT)
            try:
                page.goto(target_url, timeout=30000, wait_until="domcontentloaded")
            except Exception:
                pass

            print("\n" + "=" * 60)
            print("  Chrome 已打开。请在浏览器中完成下面操作：")
            print("  1. 登录 ScienceDirect / 学校机构账号")
            print("  2. 确认能正常打开一篇有权限的文章")
            print("  3. 回到终端按 Enter，继续执行后续抓取")
            print("=" * 60)
            _wait_for_user(
                "  >>> 回到终端后按 Enter 继续\n"
                "  >>> 非交互模式下请在 %TEMP% 下创建 scraper_continue.signal 文件"
            )

            if not keep_page_open:
                try:
                    page.close()
                except Exception:
                    pass
        return True

    # ── PDF 下载（Chrome CDP）────────────────────────────────────────────────

    # 隐藏 CDP 自动化特征的脚本
    _STEALTH_SCRIPT = "/* no-op */"

    @staticmethod
    def _page_access_state(page):
        """判断 Playwright 页面状态：ok / challenge / blocked / login / unknown。"""
        try:
            url = (page.url or "").lower()
            title = ""
            try:
                title = page.title() or ""
            except Exception:
                pass
            body = ""
            try:
                if page.query_selector("body"):
                    body = page.inner_text("body")[:4000]
            except Exception:
                pass
            text = f"{title}\n{body}".lower()
            if "crasolve" in url or any(s in text for s in _CF_CHALLENGE_SIGNALS):
                return "challenge"
            if "there was a problem providing" in text or "access denied" in text:
                return "blocked"
            if "sciencedirect.com" not in url:
                return "login"
            if "sign in" in text and "remote access" not in text:
                return "login"
            if "/abs/" in url:
                return "login"
            return "ok"
        except Exception:
            return "unknown"

    def _wait_manual_verification(self, page, context_label=""):
        """Cloudflare 人机验证：请使用者在 Chrome 窗口中手动完成后继续（最多 3 轮）。"""
        for round_no in range(1, 4):
            label = f" — {context_label}" if context_label else ""
            print(f"\n  [!] 检测到 Cloudflare 人机验证（第 {round_no}/3 轮）{label}")
            print("  请在打开的 Chrome 窗口中手动完成人机验证（勾选 / 图片验证 / 等待跳转）。")
            print("  验证通过后页面会自动进入文章；完成后回到终端按 Enter 继续。")
            print("  非交互环境（AI 工具）：按下方提示创建信号文件后会自动继续。")
            _wait_for_user(
                "  >>> 完成人机验证后继续\n"
                "  >>> 非交互模式下请在 %TEMP% 下创建 scraper_continue.signal 信号文件"
            )
            for _ in range(40):
                state = self._page_access_state(page)
                if state != "challenge":
                    return state
                time.sleep(0.5)
        return "challenge"

    def _open_article_for_pdf(self, page, article_url):
        """加载文章页并等待 View PDF 按钮；出现人机验证时请使用者手动完成。

        返回 (ok: bool, reason: str)。使用 domcontentloaded 而不是 networkidle，
        避免 Cloudflare 验证页让 networkidle 一直挂起直到超时。
        """
        try:
            page.goto(article_url, timeout=30000, wait_until="domcontentloaded")
        except Exception as e:
            return False, f"页面加载失败: {e}"

        deadline = time.time() + 180
        ok_since = None
        while time.time() < deadline:
            try:
                if page.query_selector('a[href*="pdfft"]'):
                    return True, ""
            except Exception:
                pass
            state = self._page_access_state(page)
            if state == "challenge":
                ok_since = None
                # 先等几秒，看 Cloudflare 是否自动通过
                auto_until = time.time() + 5
                passed = False
                while time.time() < auto_until:
                    time.sleep(0.5)
                    try:
                        if page.query_selector('a[href*="pdfft"]'):
                            return True, ""
                    except Exception:
                        pass
                    if self._page_access_state(page) != "challenge":
                        passed = True
                        break
                if not passed:
                    state = self._wait_manual_verification(page, article_url)
                    if state == "challenge":
                        return False, "人机验证超过 3 轮仍未通过（请确认网络 / VPN 与登录状态）"
                    if state == "blocked":
                        return False, "被风控/机器人验证拦截（problem providing / access denied）"
                    if state == "login":
                        return False, "需要机构登录（页面跳转登录页或仅有摘要权限）"
                continue
            if state == "blocked":
                return False, "被风控/机器人验证拦截（problem providing / access denied）"
            if state == "login":
                return False, "需要机构登录（页面跳转登录页或仅有摘要权限）"
            if state == "ok":
                if ok_since is None:
                    ok_since = time.time()
                elif time.time() - ok_since > 15:
                    return False, "无 PDF 按钮（可能无权限或非 Elsevier 期刊）"
            else:
                ok_since = None
            time.sleep(0.5)
        return False, "等待文章页加载超时（未找到 PDF 按钮）"

    def _fresh_cookie_header(self, ctx):
        """从当前 Chrome 上下文重新读取 Cookie（人机验证通过后可能新增 clearance cookie）。"""
        try:
            cookies = ctx.cookies([
                "https://www.sciencedirect.com",
                "https://www.sciencedirectassets.com",
                "https://pdf.sciencedirectassets.com",
                "https://www.elsevier.com",
            ])
            return "; ".join(f"{c['name']}={c['value']}" for c in cookies)
        except Exception:
            return ""

    def _download_pdf_via_browser(self, page, ctx):
        """在当前文章页取得 View PDF 链接，在新标签页内用浏览器 fetch 取回真实 PDF 字节。

        不依赖 curl_cffi：Cloudflare 会对非浏览器请求返回人机验证 HTML（即使带 Cookie 和
        正确 UA），而浏览器已通过验证；在 PDF 标签页上下文内 fetch 同一 URL 可拿到真实 PDF。
        返回 (bytes | None, note)。
        """
        import base64
        import json as _json
        import urllib.parse
        import urllib.request
        try:
            href = page.eval_on_selector('a[href*="pdfft"]', 'el => el.href') or ""
        except Exception:
            href = ""
        if not href:
            return None, "未找到 View PDF 链接"

        debug_base = f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
        tab_id = ""
        try:
            req = urllib.request.Request(
                f"{debug_base}/json/new?{urllib.parse.quote(href, safe=':/?&=%')}",
                method="PUT")
            with urllib.request.urlopen(req, timeout=20) as r:
                tab = _json.loads(r.read())
            tab_id = tab.get("id") or ""
        except Exception as e:
            return None, f"无法打开 PDF 标签页: {e}"
        if not tab_id:
            return None, "无法创建 PDF 标签页"

        try:
            asset_url = ""
            ws_url = ""
            deadline = time.time() + 40
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(f"{debug_base}/json", timeout=5) as r:
                        targets = _json.loads(r.read())
                except Exception:
                    targets = []
                for t in targets:
                    if t.get("id") != tab_id:
                        continue
                    u = t.get("url") or ""
                    if "sciencedirectassets.com" in u or u.lower().split("?")[0].endswith(".pdf"):
                        asset_url = u
                        ws_url = t.get("webSocketDebuggerUrl") or ""
                    break
                if asset_url:
                    break
                time.sleep(0.5)
            if not asset_url:
                return None, "PDF 标签页未跳转到 PDF 资产地址（可能被验证/登录拦截）"

            import websocket
            ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
            try:
                expr = "(" + _PDF_FETCH_JS + ")()"
                ws.send(_json.dumps({"id": 1, "method": "Runtime.evaluate",
                                     "params": {"expression": expr, "awaitPromise": True,
                                                "returnByValue": True}}))
                resp = None
                deadline = time.time() + 60
                while time.time() < deadline:
                    try:
                        msg = _json.loads(ws.recv())
                    except Exception:
                        continue
                    if msg.get("id") == 1:
                        resp = msg
                        break
                val = ((resp or {}).get("result", {}).get("result", {}) or {}).get("value")
                if isinstance(val, str) and val:
                    try:
                        val = _json.loads(val)
                    except Exception:
                        pass
                data_obj = val if isinstance(val, dict) else {}
                if (data_obj.get("ok") and data_obj.get("head") == [37, 80, 68, 70]
                        and data_obj.get("b64")):
                    data = base64.b64decode(data_obj["b64"])
                    if data[:4] == b"%PDF" and len(data) > 10000:
                        return data, f"已从浏览器取回 {len(data):,} 字节"
                    return None, f"浏览器返回的不是有效 PDF（{len(data)} 字节）"
                return None, f"浏览器内取回 PDF 失败: {str(data_obj)[:120]}"
            finally:
                try:
                    ws.close()
                except Exception:
                    pass
        finally:
            try:
                urllib.request.urlopen(f"{debug_base}/json/close/{tab_id}", timeout=10).read()
            except Exception:
                pass
    def _open_pdf_for_manual_download(self, page):
        """在新标签页打开该论文的 PDF 页面并保留给使用者手动下载。返回 (ok, note)。"""
        import json as _json
        import urllib.parse
        import urllib.request
        try:
            href = page.eval_on_selector('a[href*="pdfft"]', 'el => el.href') or ""
        except Exception:
            href = ""
        if not href:
            return False, "未找到 View PDF 链接"
        debug_base = f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
        try:
            req = urllib.request.Request(
                f"{debug_base}/json/new?{urllib.parse.quote(href, safe=':/?&=%')}",
                method="PUT")
            with urllib.request.urlopen(req, timeout=20) as r:
                tab = _json.loads(r.read())
            if tab.get("id"):
                return True, "已在新标签页打开，请手动下载/保存"
            return False, "无法创建标签页"
        except Exception as e:
            return False, f"打开手动下载页面失败: {e}"

    def _check_sd_access(self, ctx, test_pii=None):
        """
        检查当前 Chrome 是否有机构全文访问权限。
        返回 True 表示有权限，False 表示需要登录 / 仍处于人机验证。
        """
        check_page = ctx.new_page()
        try:
            check_page.add_init_script(self._STEALTH_SCRIPT)
            if test_pii:
                url = f"{self.BASE_URL}/science/article/pii/{test_pii}"
            else:
                url = self.BASE_URL
            try:
                check_page.goto(url, timeout=25000, wait_until="domcontentloaded")
            except Exception:
                pass
            time.sleep(2)
            state = self._page_access_state(check_page)
            for _ in range(10):
                if state != "unknown":
                    break
                time.sleep(0.5)
                state = self._page_access_state(check_page)
            if state == "challenge":
                state = self._wait_manual_verification(check_page, "机构访问权限检查")
            return state == "ok"
        except Exception:
            return False
        finally:
            check_page.close()

    def _wait_for_login(self, ctx, test_pii=None):
        """
        打开 ScienceDirect 文章页（触发 CARSI 自动重定向），提示用户完成机构登录，
        等待用户在终端按 Enter 确认。
        """
        login_page = ctx.new_page()
        try:
            login_page.add_init_script(self._STEALTH_SCRIPT)
            # 直接访问文章页会触发 CARSI 重定向，比主页更直接
            target = (
                f"{self.BASE_URL}/science/article/pii/{test_pii}"
                if test_pii else self.BASE_URL
            )
            login_page.goto(target, timeout=20000, wait_until="domcontentloaded")
        except Exception:
            pass

        print("\n" + "="*60)
        print("  Chrome 窗口可能已跳转到机构登录页（CARSI/深技大）")
        print("  请在 Chrome 中完成登录：")
        print("  · 若显示 SZTU 登录页：直接输入工号/密码登录")
        print("  · 若显示 ScienceDirect：点右上角 Sign in → Access through")
        print("    your institution → 搜索选择你的学校 → 完成登录")
        print("  登录完成后，回到终端按 Enter 继续…")
        print("="*60)
        _wait_for_user(
            "  >>> 登录完成后回到终端按 Enter 继续\n"
            "  >>> 非交互模式下请在 %TEMP% 下创建 scraper_continue.signal 文件"
        )

        try:
            login_page.close()
        except Exception:
            pass

    def download_pdfs_via_chrome(self, results, output_dir):
        """
        通过 Chrome DevTools Protocol 驱动 Chrome 下载 PDF。
        脚本会自动：
          ① 复制默认 Chrome Profile 的持久化 Cookie（可能保留部分登录状态）
          ② 启动带调试端口的 Chrome（不影响你正常使用的 Chrome 数据）
          ③ 检查机构访问权限，若未登录则提示你在 Chrome 中登录（一次性）
          ④ 逐篇访问 PDF 页面并下载到 pdfs/ 子目录
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("[错误] 需要 playwright：pip install playwright && playwright install chromium")
            return

        pdf_dir = os.path.join(output_dir, "pdfs")
        os.makedirs(pdf_dir, exist_ok=True)
        total = len(results)
        success = skip = fail = existing = 0
        manual = 0
        manual_items = []

        print(f"\n[Chrome PDF 下载]  共 {total} 篇，保存至 {pdf_dir}")

        # 如果调试端口未就绪，自动启动 Chrome
        chrome_proc = None
        if not self._is_chrome_debug_ready():
            print("  调试端口未就绪，自动启动 Chrome...")
            chrome_proc = self._launch_chrome_with_debug()
            if not self._is_chrome_debug_ready():
                print("\n[错误] Chrome 调试端口仍不可用，PDF 下载中止")
                log_path = os.path.join(tempfile.gettempdir(), "chrome_debug.log")
                print(f"  请查看日志：{log_path}")
                return
        else:
            print("  已检测到 Chrome 调试端口 ✓")

        with sync_playwright() as p:
            try:
                browser = p.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
                )
            except Exception as e:
                print(f"\n[错误] 连接 Chrome 失败：{e}")
                return

            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            print("  已连接 Chrome ✓")

            # 检查机构访问权限，取第一篇有 pii 的文章测试
            test_pii = next((a["pii"] for a in results if a.get("pii")), None)
            print("  检查机构访问权限...")
            if not self._check_sd_access(ctx, test_pii):
                # 需要登录
                self._wait_for_login(ctx)
                # 再次检查
                if not self._check_sd_access(ctx, test_pii):
                    print("\n[警告] 仍未检测到机构全文权限，将尝试继续下载（部分论文可能失败）")
                else:
                    print("  机构访问权限确认 ✓")
            else:
                print("  机构访问权限确认 ✓")

            print()

            # 提取浏览器 cookies 供后续 HTTP 下载使用
            browser_cookies = ctx.cookies([
                "https://www.sciencedirect.com",
                "https://www.sciencedirectassets.com",
                "https://pdf.sciencedirectassets.com",
                "https://www.elsevier.com",
            ])
            cookie_header = "; ".join(
                f"{c['name']}={c['value']}" for c in browser_cookies
            )
            dl_session = curl_requests.Session(impersonate="chrome124", **_proxy_kwargs())
            _DL_HEADERS = {
                "Cookie": cookie_header,
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/146.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                          "image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "sec-fetch-dest": "document",
                "sec-fetch-mode": "navigate",
            }

            for idx, article in enumerate(results, 1):
                pii = article.get("pii", "")
                title_short = article.get("title", "")[:55]
                if not pii:
                    print(f"  [{idx}/{total}] 跳过（无 PII）: {title_short}")
                    skip += 1
                    continue

                filename = self._make_pdf_filename(idx, article)
                filepath = os.path.join(pdf_dir, filename)

                if os.path.exists(filepath):
                    print(f"  [{idx}/{total}] 已存在，跳过: {filename}")
                    existing += 1
                    continue

                article_url = f"{self.BASE_URL}/science/article/pii/{pii}"

                # 每篇最多自动尝试 3 次（策略A算第 1 次）；仍失败 → 打开 PDF 页面供手动下载并继续下一篇
                max_attempts = 3
                attempts_done = 0
                last_reason = ""
                downloaded = False
                page = None

                # 尝试 1：策略 A —— 用搜索结果里的 pdf_url 直接 HTTP 下载
                pdf_url_from_search = article.get("pdf_url", "")
                if pdf_url_from_search and "pdfft" in pdf_url_from_search:
                    attempts_done = 1
                    try:
                        headers_a = dict(_DL_HEADERS)
                        headers_a["Referer"] = article_url
                        headers_a["sec-fetch-site"] = "same-origin"
                        resp = dl_session.get(
                            pdf_url_from_search,
                            headers=headers_a,
                            allow_redirects=True,
                            timeout=60,
                        )
                        is_pdf, reason = _classify_pdf_response(resp)
                        if is_pdf:
                            with open(filepath, "wb") as f:
                                f.write(resp.content)
                            size_kb = os.path.getsize(filepath) // 1024
                            print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)  [直连，第 1/{max_attempts} 次尝试]")
                            success += 1
                            downloaded = True
                        else:
                            last_reason = reason
                            print(f"  [{idx}/{total}] 第 1/{max_attempts} 次直连失败（{reason}），改用浏览器内获取…")
                    except Exception as e:
                        last_reason = str(e)
                        print(f"  [{idx}/{total}] 第 1/{max_attempts} 次直连异常（{e}），改用浏览器内获取…")

                # 尝试 2~3（或 1~3）：策略 B —— 在浏览器内取回真实 PDF 字节
                while not downloaded and attempts_done < max_attempts:
                    attempts_done += 1
                    try:
                        if page is None or page.is_closed():
                            page = ctx.new_page()
                            page.add_init_script(self._STEALTH_SCRIPT)
                            ok, reason = self._open_article_for_pdf(page, article_url)
                            if not ok:
                                last_reason = reason
                                print(f"  [{idx}/{total}] 第 {attempts_done}/{max_attempts} 次尝试失败: {reason}: {title_short[:40]}")
                                try:
                                    page.close()
                                except Exception:
                                    pass
                                page = None
                                if attempts_done < max_attempts:
                                    time.sleep(2)
                                continue

                        pdf_bytes, note = self._download_pdf_via_browser(page, ctx)
                        if pdf_bytes:
                            with open(filepath, "wb") as f:
                                f.write(pdf_bytes)
                            size_kb = len(pdf_bytes) // 1024
                            print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)  [浏览器内获取，第 {attempts_done}/{max_attempts} 次尝试]")
                            success += 1
                            downloaded = True
                            break
                        last_reason = note
                        print(f"  [{idx}/{total}] 第 {attempts_done}/{max_attempts} 次尝试失败: {note}: {title_short[:35]}")
                    except Exception as e:
                        last_reason = str(e)
                        print(f"  [{idx}/{total}] 第 {attempts_done}/{max_attempts} 次尝试异常: {title_short[:35]} ({e})")
                        try:
                            if page is not None:
                                page.close()
                        except Exception:
                            pass
                        page = None
                    if attempts_done < max_attempts:
                        time.sleep(2)

                if downloaded:
                    try:
                        if page is not None:
                            page.close()
                    except Exception:
                        pass
                    if idx < total:
                        time.sleep(random.uniform(3, 6))
                    continue

                # 连续 3 次自动下载失败：打开 PDF 页面供使用者手动下载，然后继续下一篇（不等候）
                opened, open_note = False, last_reason
                try:
                    if page is None or page.is_closed():
                        page = ctx.new_page()
                        page.add_init_script(self._STEALTH_SCRIPT)
                        self._open_article_for_pdf(page, article_url)
                    if page is not None and not page.is_closed():
                        opened, open_note = self._open_pdf_for_manual_download(page)
                except Exception as e:
                    opened, open_note = False, str(e)
                try:
                    if page is not None:
                        page.close()
                except Exception:
                    pass
                if opened:
                    manual += 1
                    manual_items.append((idx, filename, title_short))
                    print(f"  [{idx}/{total}] ⚠ 自动下载连续 {max_attempts} 次失败：{title_short[:40]}")
                    print(f"             → 已在 Chrome 新标签页打开该论文的 PDF 页面，请使用者手动下载并保存到：{pdf_dir}")
                    print("             → 脚本不等待，继续处理下一篇…")
                else:
                    fail += 1
                    print(f"  [{idx}/{total}] ✗ 自动下载连续 {max_attempts} 次失败，且无法打开手动下载页面（{open_note}）: {title_short[:35]}")

                if idx < total:
                    time.sleep(random.uniform(2, 4))

        print(f"\n[完成] 成功: {success}  已存在: {existing}  需手动下载: {manual}  失败: {fail}  跳过: {skip}")
        if chrome_proc is not None:
            print(f"\n  提示：调试用的 Chrome 仍在运行 (PID {chrome_proc.pid})")
            if platform.system() == "Windows":
                print("  如需关闭：taskkill /F /IM chrome.exe")
            else:
                print("  如需关闭：pkill -f 'Google Chrome'")
        if manual:
            print(f"\n  ℹ️ 共 {manual} 篇需要使用者手动下载（已在 Chrome 新标签页打开对应 PDF 页面，请手动保存到 {pdf_dir}）：")
            for i, fn, t in manual_items:
                print(f"     [{i}/{total}] {t}  → 建议文件名：{fn}")
        return success + existing + manual


# ──────────────────────────────────────────────────────────────────────────────
# 降级策略：curl_cffi (TLS指纹) → CDP (真实Chrome)
# cookie: browser_cookie3 → CDP启动Chrome提取
# PDF下载失败时始终保留CSV信息表格
# ──────────────────────────────────────────────────────────────────────────────

CDP_PORT = 9222


def _prepare_debug_profile(profile_dir):
    """把默认 Chrome Profile 的关键状态复制到调试 Profile 目录。

    这样通过调试端口启动的 Chrome 与用户日常浏览器一致，保留机构账号登录态；
    `_launch_chrome_with_debug` 与 `_ensure_chrome_for_cdp` 共用本函数，确保
    调试 Chrome 的 Profile 目录统一（%TEMP%/chrome_dbg_profile）。
    """
    import shutil

    if platform.system() == "Windows":
        default_profile = os.path.expandvars(
            r"%LOCALAPPDATA%\Google\Chrome\User Data\Default"
        )
    else:
        default_profile = os.path.expanduser(
            "~/Library/Application Support/Google/Chrome/Default"
        )
    tmp_default = os.path.join(profile_dir, "Default")
    os.makedirs(tmp_default, exist_ok=True)

    # 不只复制 Cookies，还同步一部分浏览器状态。
    # 否则调试 Chrome 只有 cookie，没有本地浏览器指纹/状态，容易被站点识别为异常环境。
    files_to_copy = (
        "Cookies",
        "Cookies-journal",
        "Preferences",
        "Secure Preferences",
        "History",
        "Visited Links",
        "Web Data",
        "Login Data",
    )
    dirs_to_copy = (
        "Network",
        "Local Storage",
        "Session Storage",
        "IndexedDB",
        "SharedStorage",
        "WebStorage",
    )

    # macOS Chrome 使用系统钥匙串加密 cookie，同一台机器上可正常解密
    for fname in files_to_copy:
        src = os.path.join(default_profile, fname)
        dst = os.path.join(tmp_default, fname)
        if os.path.exists(src):
            try:
                shutil.copy2(src, dst)
            except Exception as e:
                print(f"  [警告] 复制 {fname} 失败：{e}（将继续，可能需要手动登录）")

    for dname in dirs_to_copy:
        src = os.path.join(default_profile, dname)
        dst = os.path.join(tmp_default, dname)
        if os.path.exists(src):
            try:
                shutil.copytree(src, dst, dirs_exist_ok=True)
            except Exception as e:
                print(f"  [警告] 同步目录 {dname} 失败：{e}（将继续）")
                msg = str(e).lower()
                if "另一个程序正在使用" in str(e) or "being used by another process" in msg:
                    print("  提示：Chrome 正在运行并锁定了 Cookie 数据库；请先完全关闭 Chrome 后重试，"
                          "否则调试 Chrome 将没有登录态。")

    # Chrome 的 Cookie 解密密钥保存在 User Data 根目录的 Local State。
    # 只复制 Default/ 而不同步 Local State，调试 Chrome 无法解密已复制的 Cookie（登录态丢失）。
    local_state_src = os.path.join(os.path.dirname(default_profile), "Local State")
    if os.path.exists(local_state_src):
        try:
            shutil.copy2(local_state_src, os.path.join(profile_dir, "Local State"))
        except Exception as e:
            print(f"  [警告] 复制 Local State 失败：{e}（可能无法保留登录态）")

    # 仅清理调试 profile 的残留锁文件，不影响用户正在使用的 Chrome。
    for lock in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lf = os.path.join(profile_dir, lock)
        try:
            os.remove(lf)
        except FileNotFoundError:
            pass


def _chrome_debug_ready():
    """检查 Chrome 调试端口是否已开启。"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=3) as r:
            return True
    except Exception:
        return False


def _ensure_chrome_for_cdp():
    """确保 Chrome 调试端口可用（统一使用带登录态的 chrome_dbg_profile）。
    若未开启则尝试启动。返回 True/False。"""
    if _chrome_debug_ready():
        print("  ✓ Chrome 调试端口已就绪")
        return True

    print("  Chrome 调试端口未开启，正在启动 Chrome 调试模式…")
    try:
        if platform.system() == "Windows":
            chrome = os.environ.get("CHROME_BIN", "C:/Program Files/Google/Chrome/Application/chrome.exe")
            if not os.path.exists(chrome):
                alt = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
                if alt and os.path.exists(alt):
                    chrome = alt
        else:
            chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

        profile_dir = os.path.join(tempfile.gettempdir(), "chrome_dbg_profile")
        _prepare_debug_profile(profile_dir)  # 复制默认 Profile 的 Cookie/状态，避免未登录

        cmd = [
            chrome,
            f"--remote-debugging-port={CDP_PORT}",
            f"--remote-allow-origins=http://127.0.0.1:{CDP_PORT}",
            f"--user-data-dir={profile_dir}",
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        proxy = _network_proxy()
        if proxy:
            cmd.append(f"--proxy-server={proxy}")
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(15):
            time.sleep(1)
            if _chrome_debug_ready():
                print("  ✓ Chrome 调试模式已启动")
                return True
        print("  ✗ Chrome 启动超时，请手动运行：")
        print(f"    {chrome} --remote-debugging-port={CDP_PORT}")
        return False
    except Exception as e:
        print(f"  ✗ 启动 Chrome 失败: {e}")
        return False


def _save_results_always(scraper, results, base, output_dir, fmt="csv"):
    """保存搜索结果表格（信息表格）。返回保存的文件路径列表。"""
    paths = []
    if fmt in ("xlsx", "all"):
        scraper.save_to_xlsx(results, base + ".xlsx", output_dir)
        paths.append(os.path.join(output_dir, base + ".xlsx"))
    if fmt in ("csv", "all"):
        scraper.save_to_csv(results, base + ".csv", output_dir)
        paths.append(os.path.join(output_dir, base + ".csv"))
    if fmt in ("json", "all"):
        scraper.save_to_json(results, base + ".json", output_dir)
        paths.append(os.path.join(output_dir, base + ".json"))
    return paths


def _count_valid_pdfs(output_dir):
    """统计 output_dir/pdfs 下的有效 PDF 数量（非空且文件头为 %PDF）。"""
    pdf_dir = os.path.join(output_dir, "pdfs")
    if not os.path.isdir(pdf_dir):
        return 0
    count = 0
    for fname in os.listdir(pdf_dir):
        if not fname.lower().endswith(".pdf"):
            continue
        fpath = os.path.join(pdf_dir, fname)
        try:
            if os.path.getsize(fpath) > 0:
                with open(fpath, "rb") as f:
                    if f.read(4) == b"%PDF":
                        count += 1
        except Exception:
            pass
    return count


def _report_pdf_outcome(output_dir):
    """按磁盘上的实际文件打印 PDF 下载结果，返回有效 PDF 数量。"""
    n = _count_valid_pdfs(output_dir)
    pdf_dir = os.path.join(output_dir, "pdfs")
    if n:
        print(f"  ✓ PDF 下载完成：{n} 篇，位于 {pdf_dir}")
    else:
        print("  ⚠️  未检测到有效 PDF 文件（无法下载 PDF）")
    return n


def _build_outcome_summary(priority, pdf_count, output_dir, saved_paths):
    """生成结尾总结文本，明确本次成果是「PDF + 信息表格」还是「仅信息表格」。"""
    lines = []
    if priority == "table":
        lines.append("完成！成果类型：仅信息表格（按您的优先级跳过 PDF 下载）")
    elif priority == "pdf-only":
        if pdf_count:
            lines.append(f"完成！成果类型：仅 PDF {pdf_count} 篇（按您的优先级未保存信息表格）")
        else:
            lines.append("完成！成果类型：无（PDF 下载失败，且按您的优先级未保存信息表格）")
    else:
        if pdf_count:
            lines.append(f"完成！成果类型：PDF {pdf_count} 篇 + 信息表格")
        else:
            lines.append("完成！成果类型：仅信息表格（未下载到 PDF）")
    lines.append(f"输出目录：{output_dir}")
    if pdf_count:
        lines.append(f"PDF 目录：{os.path.join(output_dir, 'pdfs')}")
    if saved_paths:
        lines.append("信息表格：" + ", ".join(saved_paths))
    elif priority != "pdf-only":
        lines.append("信息表格：未保存")
    return "\n".join(lines)


def _pdf_download_fallback(scraper, results, output_dir, table_saved=True):
    """PDF 下载降级链：优先 PDF，逐级降级，前一级 0 成功才进入下一级。

    顺序：
      ① download_pdfs_via_chrome  （策略A pdf_url 直连优先 + 策略B CDP 点击）
      ② download_pdfs             （主方法：CDP 点击 → 捕获 URL → curl_cffi 直连）
      ③ cdp_download_pdfs         （纯 CDP：在 PDF 标签页内 fetch 取回真实字节；先确保带登录态的调试 Chrome）
      ④ download_pdfs_devtools    （websocket-client 拦截响应；内部自动启动调试 Chrome）
    返回磁盘上有效 PDF 数量（0 表示未下载到任何 PDF，仅保留信息表格）。
    """
    print("\n[PDF 下载]")

    # ① Chrome 下载（策略 A 直连优先 + 策略 B CDP 点击）
    if HAS_PLAYWRIGHT:
        print("  尝试 ① Chrome 下载（策略A pdf_url 直连优先）…")
        try:
            if scraper.download_pdfs_via_chrome(results, output_dir):
                return _report_pdf_outcome(output_dir)
        except Exception as e:
            print(f"  ✗ ① 异常: {e}")
    else:
        print("  - 跳过 ①：未安装 playwright")

    # ② 主方法：CDP 点击 View PDF → 捕获 URL → curl_cffi 直连
    if HAS_PLAYWRIGHT:
        print("  尝试 ② 主方法 PDF 下载…")
        try:
            if scraper.download_pdfs(results, output_dir):
                return _report_pdf_outcome(output_dir)
        except Exception as e:
            print(f"  ✗ ② 异常: {e}")

    # ③ 纯 CDP 浏览器内 fetch（需 cdp_scraper + 带登录态的调试 Chrome）
    if HAS_CDP:
        print("  尝试 ③ CDP PDF 下载…")
        try:
            if not _chrome_debug_ready():
                _ensure_chrome_for_cdp()
            if _chrome_debug_ready():
                if cdp_download_pdfs(results, output_dir):
                    return _report_pdf_outcome(output_dir)
            else:
                print("  ✗ ③ 无法启动 Chrome 调试模式")
        except Exception as e:
            print(f"  ✗ ③ 异常: {e}")
    else:
        print("  - 跳过 ③：cdp_scraper.py 不可用")

    # ④ DevTools websocket 拦截
    if HAS_WEBSOCKET:
        print("  尝试 ④ DevTools PDF 下载…")
        try:
            if scraper.download_pdfs_devtools(results, output_dir):
                return _report_pdf_outcome(output_dir)
        except Exception as e:
            print(f"  ✗ ④ 异常: {e}")
    else:
        print("  - 跳过 ④：未安装 websocket-client")

    if table_saved:
        print("  ⚠️  所有 PDF 下载方式均失败：本次仅生成信息表格（CSV/XLSX/JSON，见上方路径），未下载到 PDF")
    else:
        print("  ⚠️  所有 PDF 下载方式均失败，且按您的优先级未保存信息表格")
    return 0



def _input_int(prompt, default):
    raw = input(f"{prompt} [默认 {default}]: ").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default

def _input_required(prompt):
    """必填输入：留空会一直重问，确保使用者亲自回答要找什么文献。"""
    while True:
        raw = input(f"{prompt}: ").strip()
        if raw:
            return raw
        print("  此项必填，请输入后再继续。")


def _input_optional(prompt):
    raw = input(f"{prompt} [留空跳过]: ").strip()
    return raw if raw else None


# ── 询问使用者：登录状态 / Cookie 来源 / 下载设置 ───────────────────────────────

def _ask_login_cookie_choice():
    """交互询问登录状态与 Cookie 来源。返回 dict。"""
    print("\n【登录状态与 Cookie 来源】")
    print("  请确认：您是否已在本机 Chrome 中登录机构账号（学校/机构订阅账号）？")
    print("    1. 已登录 —— 自动读取 Cookie（browser_cookie3 磁盘优先，推荐）")
    print("    2. 已登录 —— 通过 CDP 从真实 Chrome 提取（含 session cookie）")
    print("    3. 使用手动导出的 Cookie JSON 文件")
    print("    4. 尚未登录 —— 先打开 Chrome 登录机构账号")
    print("    5. 未登录，游客身份继续（只能搜索元数据，通常无法下载 PDF）")
    raw = input("  请选择 [1-5，默认 1]: ").strip() or "1"
    if raw == "2":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": True, "open_login": False}
    if raw == "3":
        path = _input_optional("  Cookie 文件路径（如 cookies.json）")
        return {"cookies_file": path, "use_browser_cookies": False,
                "use_cdp_cookies": False, "open_login": False}
    if raw == "4":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": True, "open_login": True}
    if raw == "5":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": False, "open_login": False}
    # 1 / 默认：已登录自动读取；browser_cookie3 未安装时提示并走 CDP
    if HAS_BROWSER_COOKIE3:
        return {"cookies_file": None, "use_browser_cookies": True,
                "use_cdp_cookies": False, "open_login": False}
    print("  （browser_cookie3 未安装，将改用 CDP 从 Chrome 提取 Cookie）")
    return {"cookies_file": None, "use_browser_cookies": False,
            "use_cdp_cookies": True, "open_login": False}


def _ask_cookie_fallback(scraper, reason):
    """Cookie 读取失败时（交互）询问使用者下一步，不静默替使用者选择。
    返回 False 表示使用者选择退出；True 表示继续。"""
    print(f"\n  ⚠️  {reason}")
    print("  请选择下一步：")
    print("    1. 改用 CDP 从 Chrome 提取（含 session cookie，默认）")
    print("    2. 改用手动 Cookie JSON 文件")
    print("    3. 以游客身份继续（仅元数据，可能无法下载 PDF）")
    print("    4. 退出程序（先检查 Chrome 登录状态后再运行）")
    try:
        raw = input("  请选择 [1-4，默认 1]: ").strip() or "1"
    except EOFError:
        return True
    if raw == "1":
        try:
            _, needs_login = scraper._ensure_cookies_with_cdp()
            if scraper._cookie_dict:
                print(f"  ✓ 已通过 CDP 提取 {len(scraper._cookie_dict)} 个 Cookie（含 session）")
            else:
                print("  ⚠️  CDP 未能提取到 Cookie")
            if needs_login:
                print("  ⚠️  Chrome 中未检测到机构访问权限，请先在 Chrome 登录机构账号")
        except Exception as e:
            print(f"  ⚠️  CDP 提取 Cookie 失败: {e}")
        return True
    if raw == "2":
        path = _input_optional("  Cookie 文件路径（如 cookies.json）")
        if path:
            scraper._load_cookies(path)
        if not scraper._cookie_dict:
            print("  ⚠️  未能从该文件读取到有效 Cookie，将以无 Cookie 状态继续")
        return True
    if raw == "4":
        return False
    print("  → 以游客身份继续（仅元数据）")
    return True


def _setup_scraper_interactive():
    """交互式完成「登录状态询问 → Cookie 来源 → 创建抓取器 → 读取失败再询问」。
    返回 ScienceDirectScraper 实例；使用者选择退出时返回 None。"""
    info = _ask_login_cookie_choice()
    scraper = ScienceDirectScraper(
        cookies_file=info["cookies_file"],
        use_browser_cookies=info["use_browser_cookies"],
    )

    if info["open_login"]:
        ok = scraper.open_chrome_for_login(keep_page_open=True)
        if not ok:
            return None
        info["use_cdp_cookies"] = True

    if info["use_cdp_cookies"]:
        try:
            _, needs_login = scraper._ensure_cookies_with_cdp()
            if scraper._cookie_dict:
                print(f"  ✓ 已通过 CDP 提取 {len(scraper._cookie_dict)} 个 Cookie（含 session）")
            if needs_login:
                print("  ⚠️  Chrome 中未检测到机构访问权限，请先在 Chrome 登录机构账号")
            if not scraper._cookie_dict:
                if not _ask_cookie_fallback(scraper, "CDP 未能提取到有效 Cookie。"):
                    return None
        except Exception as e:
            if not _ask_cookie_fallback(scraper, f"CDP 提取 Cookie 失败: {e}"):
                return None
    elif info["use_browser_cookies"] and not scraper._cookie_dict:
        if not _ask_cookie_fallback(
                scraper, "未能从 Chrome 磁盘读取到有效 Cookie（可能未登录或 browser_cookie3 不可用）。"):
            return None
    elif info["cookies_file"] and not scraper._cookie_dict:
        if not _ask_cookie_fallback(scraper, "未能从指定文件读取到有效 Cookie。"):
            return None

    return scraper


def _ask_priority():
    """询问下载优先级（推荐 PDF 优先）。返回 'pdf' | 'table' | 'pdf-only'。"""
    print("\n【下载优先级】")
    print("  我们的推荐优先级：优先下载 PDF；若 PDF 失败/无权限，则保留信息表格（CSV/XLSX/JSON）作为降级。")
    print("    1. 同意推荐 —— PDF 优先，失败回退信息表格  [默认]")
    print("    2. 仅生成信息表格（跳过 PDF 下载）")
    print("    3. 我有自己的优先级（请直接输入说明）")
    try:
        prio_choice = input("  请选择 [1/2/3，默认 1]: ").strip() or "1"
    except EOFError:
        return "pdf"
    if prio_choice == "2":
        return "table"
    if prio_choice == "3":
        while True:
            try:
                own = input("  请说明您的优先级（如：仅 CSV / 仅 PDF / 先表格后 PDF）: ").strip()
            except EOFError:
                return "pdf"
            low = own.lower().replace(" ", "")
            if any(k in low for k in ("仅csv", "只要csv", "只要表格", "只要信息表格", "仅信息表格",
                                      "不要pdf", "不下载pdf", "csvonly", "tableonly")):
                return "table"
            if any(k in low for k in ("仅pdf", "只要pdf", "不要表格", "不要csv", "不保存表格",
                                      "pdfonly", "onlypdf")):
                return "pdf-only"
            if any(k in low for k in ("先表格", "先csv", "表格优先", "csv优先", "先保存表格")):
                return "pdf"
            print("  未能识别您的优先级，请重新输入（示例：仅 CSV / 仅 PDF / 先表格后 PDF）")
    return "pdf"


def _ask_format():
    """询问信息表格保存格式。返回 'xlsx' | 'csv' | 'json' | 'all'。"""
    print("\n【信息表格保存格式】")
    print("    1. xlsx（Excel，默认）")
    print("    2. csv")
    print("    3. json")
    print("    4. all（xlsx + csv + json 全部保存）")
    try:
        raw = input("  请选择 [1-4，默认 1]（也可直接输入格式名）: ").strip().lower() or "1"
    except EOFError:
        return "xlsx"
    mapping = {"1": "xlsx", "2": "csv", "3": "json", "4": "all"}
    if raw in mapping:
        return mapping[raw]
    if raw in ("xlsx", "csv", "json", "all"):
        return raw
    return "xlsx"


def _ask_output_dir():
    """询问下载位置（默认 = 启动目录 cwd；使用者指定优先级最高）。"""
    default_out = os.getcwd()
    print("\n【下载位置（输出目录）】")
    print(f"  默认（启动目录）: {default_out}")
    try:
        raw = input("  请输入下载目录（直接回车使用默认）: ").strip()
    except EOFError:
        return default_out
    return os.path.abspath(raw) if raw else default_out


def _default_base_name(mode, query, journal):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    parts = [mode]
    if query:   parts.append(query.replace(" ", "_")[:20])
    if journal: parts.append(journal.replace(" ", "_")[:20])
    return "_".join(parts) + f"_{timestamp}"


def _ask_filename(default_base):
    """询问输出文件名（不含扩展名，默认带时间戳）。"""
    print("\n【输出文件名】")
    print(f"  默认（带时间戳）: {default_base}")
    try:
        raw = input("  自定义文件名（不含扩展名，回车使用默认）: ").strip()
    except EOFError:
        return default_base
    raw = raw.replace("/", "_").replace("\\", "_").strip()
    return raw or default_base


def interactive_mode():
    print("=" * 60)
    print("  ScienceDirect 论文抓取工具 v2.1")
    print("=" * 60)
    print("\n  欢迎使用交互式向导！我会一步一步问你几个问题，你不需要记命令参数。")
    print("  如果某一项不确定，除标注 * 的必填项外，可直接按 Enter 使用默认值。\n")

    # ── 网络：先询问使用者（自动检测仅作默认建议）────────────────
    _select_network(ask=_ask_network_choice, ask_first=True)

    # ── 登录状态与 Cookie 来源：先询问使用者 ────────────────────
    scraper = _setup_scraper_interactive()
    if scraper is None:
        print("\n已退出（未执行抓取）。")
        return

    # ── 先问：你想查找什么文献？（必填项不允许留空）────────────────
    print("\n【你想查找什么文献？】请回答以下检索要求（带 * 的为必填）：")
    print("\n【搜索模式】")
    modes = {
        "1": ("keyword",         "按关键词搜索"),
        "2": ("journal",         "按期刊名称浏览"),
        "3": ("journal_keyword", "在指定期刊内按关键词搜索"),
        "4": ("author",          "按作者搜索"),
        "5": ("issn",            "按期刊 ISSN 搜索"),
        "6": ("advanced",        "高级搜索（组合多个条件）"),
    }
    for k, (_, desc) in modes.items():
        print(f"  {k}. {desc}")
    while True:
        choice = input("  请选择 [1-6]: ").strip()
        if choice in modes:
            break
        print("  请输入 1-6 之间的编号。")
    mode = modes[choice][0]

    # ── 采集参数（必填项不允许留空）────────────────────────────────
    print("\n【搜索参数】")
    query = journal = author = issn = None
    if mode in ("keyword", "journal_keyword"):
        query = _input_required("  * 检索关键词 / 主题")
    if mode in ("journal", "journal_keyword"):
        journal = _input_required("  * 期刊名称")
    if mode == "author":
        author = _input_required("  * 作者姓名")
    if mode == "issn":
        issn = _input_required("  * 期刊 ISSN")
    if mode == "advanced":
        print("  以下条件至少填写一项：")
        while True:
            query   = _input_optional("  关键词 / 检索式")
            journal = _input_optional("  期刊名称")
            author  = _input_optional("  作者")
            issn    = _input_optional("  期刊 ISSN")
            if any([query, journal, author, issn]):
                break
            print("  至少需要填写一个检索条件（关键词 / 期刊 / 作者 / ISSN）。")
    date_range = _input_optional("  年份范围（如 2020-2024）")
    print("  文章类型: FLA=完整文章  REV=综述  SCO=短通讯  留空=全部")
    article_type = _input_optional("  文章类型")
    count      = _input_int("  最大抓取数量", 50)
    while True:
        sort_raw = input("  排序方式：relevance（相关度）/ date（最新优先）[默认 relevance]: ").strip()
        if sort_raw == "date-asc":
            _reject_unsupported_sort(sort_raw)
            continue
        if sort_raw in ("", "relevance", "date"):
            break
        print("  请输入 relevance 或 date。")
    sort_by = sort_raw or "relevance"

    # ── 搜索阶段：TLS 优先 → CDP 降级 ────────────────────────────
    print("\n" + "─" * 40)
    print("[搜索阶段] 优先 TLS 指纹，被拦截则自动降级 CDP")
    print("─" * 40)

    # 尝试 TLS 搜索
    results = []
    if mode == "keyword":
        results = scraper.search_by_keyword(query or "", count, sort_by, date_range, article_type)
    elif mode == "journal":
        results = scraper.search_by_journal(journal or "", count, sort_by, date_range)
    elif mode == "journal_keyword":
        results = scraper.search_by_journal_keyword(journal or "", query or "", count, sort_by, date_range)
    elif mode == "author":
        results = scraper.search_by_author(author or "", count, sort_by)
    elif mode == "issn":
        results = scraper.search_by_issn(issn or "", count, sort_by, date_range)
    elif mode == "advanced":
        results = scraper.search_advanced(query, journal, author, issn,
                                          date_range, article_type,
                                          count=count, sort_by=sort_by)

    # TLS 失败 → CDP 降级
    if not results:
        print("\n  ⚠️  TLS 指纹搜索返回 0 条结果（可能被 Cloudflare JS Challenge 拦截）")
        print("  自动降级到 CDP 搜索（使用真实 Chrome 窗口）…")
        if HAS_CDP and _ensure_chrome_for_cdp():
            try:
                results = cdp_search(query or journal or "machine learning", count, sort_by=sort_by)
                if results:
                    print(f"  ✓ CDP 搜索成功，获取 {len(results)} 条")
            except Exception as e:
                print(f"  ✗ CDP 搜索也失败: {e}")
        else:
            print("  ✗ CDP 不可用，请确认 cdp_scraper.py 存在且 Chrome 已安装")

    if not results:
        print("\n未获取到任何结果。请检查：")
        print("  1. Chrome 是否已登录机构账号")
        print("  2. 网络是否需要代理")
        print("  3. 搜索关键词是否正确")
        return

    # ── 下载优先级（先询问使用者，使用者优先级最高）──────────────
    priority = _ask_priority()

    # ── 信息表格保存格式（询问）─────────────────────────────────
    fmt = _ask_format()

    # ── 下载位置（默认启动目录 cwd；使用者指定优先级最高）───────
    custom_base = _ask_output_dir()

    # ── 输出文件名（询问，默认带时间戳）─────────────────────────
    base = _ask_filename(_default_base_name(mode, query, journal))
    output_dir = os.path.join(custom_base, base)

    # ── 保存信息表格（按优先级）─────────────────────────────────
    saved_paths = []
    if priority != "pdf-only":
        print(f"\n[保存信息表格] → {output_dir}")
        saved_paths = _save_results_always(scraper, results, base, output_dir, fmt)
    else:
        print("\n[信息表格] 按您的优先级（仅 PDF）：不保存信息表格")

    # ── PDF 下载（按优先级）─────────────────────────────────────
    pdf_count = 0
    if priority == "table":
        print("\n[PDF 下载] 按您的优先级（仅信息表格）：跳过 PDF 下载")
    else:
        try:
            pdf_count = _pdf_download_fallback(scraper, results, output_dir,
                                               table_saved=(priority != "pdf-only")) or 0
        except Exception as e:
            print(f"  ✗ PDF 下载异常: {e}")

    print(f"\n{'=' * 60}")
    print(_build_outcome_summary(priority, pdf_count, output_dir, saved_paths))
    print(f"{'=' * 60}")


# ──────────────────────────────────────────────────────────────────────────────
# 命令行入口
# ──────────────────────────────────────────────────────────────────────────────

def _print_manual_verification_notice():
    """每次运行前提醒：人机验证必须由使用者本人在 Chrome 中手动完成。"""
    print("=" * 60)
    print("  使用前提醒：搜索或下载 PDF 时，目标网站可能出现 Cloudflare 人机验证")
    print("  （如「请稍候…」/「Verify you are human」/ 勾选框 / 图片验证）。")
    print("  脚本无法自动通过验证，必须由你本人在弹出的 Chrome 窗口里手动完成；")
    print("  完成后回到终端按 Enter（非交互环境按提示创建 scraper_continue.signal 信号文件）继续。")
    print("=" * 60)


def build_parser():
    parser = argparse.ArgumentParser(
        description="ScienceDirect 论文抓取工具 v2.1 — TLS指纹优先，自动降级CDP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  python sd_scraper.py --interactive
  python sd_scraper.py --open-browser-login
  python sd_scraper.py -m keyword -q "machine learning" -n 100 --browser-cookies --format xlsx --download-pdfs
  python sd_scraper.py -m journal -j "Energy" -n 50 --browser-cookies --sort date --format xlsx
  python sd_scraper.py -m journal_keyword -j "Renewable Energy" -q "solar cell" -n 50 --browser-cookies --download-pdfs
  python sd_scraper.py -m author -a "Zhang Wei" -n 30 --browser-cookies --format all
  python sd_scraper.py -m advanced -q "deep learning" --date 2021-2024 --type REV -n 50 --browser-cookies --download-pdfs

降级策略:
  Cookie:  browser_cookie3 读磁盘（优先）→ CDP 真实 Chrome 提取（含 session）
  搜索:   curl_cffi TLS指纹（优先）→ CDP 真实Chrome（被JS Challenge拦截时）
  PDF:    Chrome 下载（策略A pdf_url直连优先）→ 主方法(CDP点击捕获URL+curl_cffi直连)
          → 浏览器内 fetch 取回真实 PDF → DevTools 拦截 → 全部失败则保留信息表格
  输出:   启动目录（默认）→ --output 指定路径（使用者指定优先级最高）
  网络:   交互终端先询问使用者（自动检测仅作默认建议）；非交互环境自动检测 VPN/代理（优先）→ 国内直连
        """,
    )
    parser.add_argument("--interactive", action="store_true", help="启动交互式向导")
    parser.add_argument("--open-browser-login", action="store_true",
                        help="先从终端打开真实 Chrome，手动完成机构登录后再继续")
    parser.add_argument("--login-only", action="store_true",
                        help="只打开 Chrome 并等待你登录，不执行搜索")
    parser.add_argument("-m", "--mode",
                        choices=["keyword", "journal", "journal_keyword",
                                 "author", "issn", "advanced"],
                        help="搜索模式")
    parser.add_argument("-q", "--query",   help="搜索关键词（支持 AND/OR/NOT）")
    parser.add_argument("-j", "--journal", help="期刊名称")
    parser.add_argument("-a", "--author",  help="作者姓名")
    parser.add_argument("--issn",          help="期刊 ISSN")
    parser.add_argument("-n", "--count",   type=int, default=None, help="最大抓取数量（默认 50）")
    parser.add_argument("--date",          help="年份范围，如 2020-2024")
    parser.add_argument("--sort",          choices=["relevance", "date", "date-asc"], default=None,
                        help="排序：relevance（默认）/ date（最新优先）/ date-asc（最早优先，ScienceDirect 接口不支持，会被拒绝）")
    parser.add_argument("--type",  dest="article_type",
                        choices=["FLA", "REV", "SCO", "EDB", "ERR", "COR"],
                        help="文章类型: FLA 完整文章 / REV 综述 / SCO 短通讯")
    parser.add_argument("--open-access",   action="store_true", help="仅抓取开放获取文章")
    parser.add_argument("--browser-cookies", dest="browser_cookies", action="store_true",
                        help="自动从本机 Chrome 读取 cookie")
    parser.add_argument("--cookies",       help="Cookie JSON 文件路径")
    parser.add_argument("--format",        choices=["xlsx", "csv", "json", "all"], default=None,
                        help="信息表格保存格式：xlsx（默认）/ csv / json / all")
    parser.add_argument("--download-pdfs", action="store_true",
                        help="下载对应 PDF（等价于 --priority pdf）")
    parser.add_argument("--priority", choices=["pdf", "table", "pdf-only"], default=None,
                        help="下载优先级: pdf=PDF优先(失败回退信息表格，默认) / table=仅信息表格 / pdf-only=仅PDF不保存表格")
    parser.add_argument("--proxy",         help="VPN/代理地址（如 http://127.0.0.1:7897），优先级高于自动检测")
    parser.add_argument("--network",       choices=["vpn", "direct"],
                        help="网络方式: vpn=使用 VPN/代理 / direct=国内直连")
    parser.add_argument("--output",        help="输出目录（默认: 启动命令时的当前目录；指定后优先级最高）")
    parser.add_argument("--filename",      help="自定义输出文件名（不含扩展名）")
    return parser


def main():
    _print_manual_verification_notice()
    parser = build_parser()
    args = parser.parse_args()

    if args.interactive or len(sys.argv) == 1:
        interactive_mode()
        return

    interactive_env = _is_interactive_stdin()

    if args.login_only and args.mode:
        print("提示: --login-only 会忽略搜索参数，只负责打开 Chrome 供你登录。")
    if args.login_only and not args.open_browser_login:
        args.open_browser_login = True

    if not args.mode and not args.login_only:
        if interactive_env:
            # 交互终端下未指定模式 → 进入完整交互向导（所有选项都会询问使用者）
            interactive_mode()
        else:
            parser.print_help()
        return

    # ── 网络：交互终端先询问使用者（自动检测仅作默认建议）；非交互自动检测 VPN/代理优先 ──
    if args.proxy or args.network:
        _select_network(cli_proxy=args.proxy, cli_network=args.network)
    elif interactive_env:
        _select_network(ask=_ask_network_choice, ask_first=True)
    else:
        _select_network()

    # ── 登录状态 / Cookie 来源 ─────────────────────────────────────
    scraper = None
    if args.open_browser_login:
        scraper = ScienceDirectScraper(cookies_file=args.cookies)
        ok = scraper.open_chrome_for_login(keep_page_open=True)
        if not ok:
            return
        if args.login_only:
            print("\nChrome 会保持打开，当前登录状态也会保留。")
            print("接下来请直接运行真正的抓取命令，例如：")
            print('python sd_scraper.py -m keyword -q "machine learning" -n 20 --browser-cookies --format xlsx --download-pdfs')
            return
        # 登录完成后从调试 Chrome 读取含 session 的 Cookie
        try:
            _, needs_login = scraper._ensure_cookies_with_cdp()
            if scraper._cookie_dict:
                print(f"  ✓ 已通过 CDP 提取 {len(scraper._cookie_dict)} 个 Cookie（含 session）")
            else:
                print("  ⚠️  CDP 未能提取到 Cookie，将尝试继续")
            if needs_login:
                print("  ⚠️  Chrome 中未检测到机构访问权限")
        except Exception as e:
            print(f"  ⚠️  CDP 提取 Cookie 失败: {e}")
    elif args.cookies or args.browser_cookies:
        scraper = ScienceDirectScraper(
            cookies_file=args.cookies,
            use_browser_cookies=args.browser_cookies,
        )
        if not scraper._cookie_dict and args.browser_cookies:
            if interactive_env:
                if not _ask_cookie_fallback(scraper, "未能读取到有效 Cookie。"):
                    return
            else:
                # 非交互环境（Claude 等）：优先用最方便完成任务的方式 → 自动 CDP 提取
                if HAS_BROWSER_COOKIE3:
                    print("  ⚠️  未能读取到有效 Cookie，尝试通过 CDP 从 Chrome 提取…")
                else:
                    print("  ⚠️  browser_cookie3 未安装，尝试通过 CDP 从 Chrome 提取…")
                try:
                    _, needs_login = scraper._ensure_cookies_with_cdp()
                    if scraper._cookie_dict:
                        print(f"  ✓ 已通过 CDP 提取 {len(scraper._cookie_dict)} 个 Cookie（含 session）")
                    else:
                        print("  ⚠️  CDP 未能提取到 Cookie，请确认 Chrome 已登录机构账号")
                    if needs_login:
                        print("  ⚠️  Chrome 中未检测到机构访问权限，请先在 Chrome 登录机构账号")
                except Exception as e:
                    print(f"  ⚠️  CDP 提取 Cookie 失败: {e}")
    elif interactive_env:
        scraper = _setup_scraper_interactive()
        if scraper is None:
            print("\n已退出（未执行抓取）。")
            return
    else:
        # 非交互环境（Claude 等）：最方便完成任务 → 自动 browser_cookie3，读取为空则 CDP 提取
        scraper = ScienceDirectScraper(use_browser_cookies=HAS_BROWSER_COOKIE3)
        if not scraper._cookie_dict:
            print("  ⚠️  未从 Chrome 磁盘读取到有效 Cookie，尝试通过 CDP 从 Chrome 提取…")
            try:
                _, needs_login = scraper._ensure_cookies_with_cdp()
                if scraper._cookie_dict:
                    print(f"  ✓ 已通过 CDP 提取 {len(scraper._cookie_dict)} 个 Cookie（含 session）")
                else:
                    print("  ⚠️  CDP 未能提取到 Cookie，将以无 Cookie 状态继续")
                if needs_login:
                    print("  ⚠️  Chrome 中未检测到机构访问权限")
            except Exception as e:
                print(f"  ⚠️  CDP 提取 Cookie 失败: {e}")

    # ── 搜索参数：交互终端下缺的参数先询问使用者；非交互用参数/默认值 ──
    query = args.query
    journal = args.journal
    author = args.author
    issn = args.issn

    def _need(value, prompt, flag):
        if value:
            return value
        if interactive_env:
            try:
                v = input(f"  {prompt}: ").strip()
            except EOFError:
                v = ""
            return v or None
        print(f"错误: 需要 {flag}")
        return None

    if args.mode == "keyword":
        query = _need(query, "搜索关键词（如 machine learning）", "-q 参数")
        if not query:
            return
    elif args.mode == "journal":
        journal = _need(journal, "期刊名称（如 Energy）", "-j 参数")
        if not journal:
            return
    elif args.mode == "journal_keyword":
        journal = _need(journal, "期刊名称（如 Energy）", "-j 参数")
        query = _need(query, "搜索关键词（如 solar cell）", "-q 参数")
        if not journal or not query:
            return
    elif args.mode == "author":
        author = _need(author, "作者姓名（如 Zhang Wei）", "-a 参数")
        if not author:
            return
    elif args.mode == "issn":
        issn = _need(issn, "期刊 ISSN（如 0360-5442）", "--issn 参数")
        if not issn:
            return

    if args.count is not None:
        count = args.count
    elif interactive_env:
        count = _input_int("  最大抓取数量", 50)
    else:
        count = 50

    if args.sort:
        sort_by = args.sort
    elif interactive_env:
        try:
            sort_raw = input("  排序方式 relevance/date [默认 relevance]: ").strip()
        except EOFError:
            sort_raw = ""
        if sort_raw == "date-asc":
            _reject_unsupported_sort(sort_raw)
            sys.exit(2)
        sort_by = sort_raw if sort_raw in ("relevance", "date") else "relevance"
    else:
        sort_by = "relevance"

    if _reject_unsupported_sort(sort_by):
        sys.exit(2)

    date_range = args.date
    if date_range is None and interactive_env:
        try:
            date_range = _input_optional("  年份范围（如 2020-2024）")
        except EOFError:
            date_range = None

    article_type = args.article_type
    if article_type is None and interactive_env:
        print("  文章类型: FLA=完整文章  REV=综述  SCO=短通讯  留空=全部")
        try:
            article_type = _input_optional("  文章类型")
        except EOFError:
            article_type = None

    open_access_only = args.open_access

    # ── 搜索阶段：TLS 优先 → CDP 降级 ────────────────────────────
    print("[搜索] 优先 TLS 指纹，被拦截则自动降级 CDP...")
    results = []
    if args.mode == "keyword":
        results = scraper.search_by_keyword(
            query, count, sort_by, date_range, article_type)
    elif args.mode == "journal":
        results = scraper.search_by_journal(
            journal, count, sort_by, date_range)
    elif args.mode == "journal_keyword":
        results = scraper.search_by_journal_keyword(
            journal, query, count, sort_by, date_range)
    elif args.mode == "author":
        results = scraper.search_by_author(author, count, sort_by)
    elif args.mode == "issn":
        results = scraper.search_by_issn(
            issn, count, sort_by, date_range)
    elif args.mode == "advanced":
        results = scraper.search_advanced(
            query=query, journal=journal, author=author,
            issn=issn, date_range=date_range, article_type=article_type,
            open_access_only=open_access_only,
            count=count, sort_by=sort_by)

    # TLS 失败 → CDP 降级
    if not results:
        print("  ⚠️  TLS 指纹搜索返回 0 条结果（可能被 Cloudflare JS Challenge 拦截）")
        print("  自动降级到 CDP 搜索（使用真实 Chrome 窗口）…")
        if HAS_CDP and _ensure_chrome_for_cdp():
            search_term = query or journal or "all"
            try:
                results = cdp_search(search_term, count, sort_by=sort_by)
                if results:
                    print(f"  ✓ CDP 搜索成功，获取 {len(results)} 条")
            except Exception as e:
                print(f"  ✗ CDP 搜索也失败: {e}")
        else:
            print("  ✗ CDP 不可用，请确认 cdp_scraper.py 存在且 Chrome 已安装")

    if not results:
        print("\n未获取到任何结果。请检查：")
        print("  1. Chrome 是否已登录机构账号")
        print("  2. 网络是否需要代理（可设置 HTTPS_PROXY 环境变量）")
        print("  3. 搜索关键词是否正确")
        return

    # ── 下载优先级：参数已指定 → 直接用；交互终端 → 询问；非交互 → 默认推荐 ──
    if args.priority is not None:
        priority = args.priority
    elif interactive_env:
        priority = _ask_priority()
    else:
        priority = "pdf"

    # ── 信息表格保存格式：参数已指定 → 直接用；交互终端 → 询问；非交互 → xlsx ──
    if args.format is not None:
        fmt = args.format
    elif interactive_env:
        fmt = _ask_format()
    else:
        fmt = "xlsx"

    # ── 下载位置：--output 最高优先；交互终端 → 询问；非交互 → 启动目录 cwd ──
    if args.output:
        output_dir = os.path.abspath(args.output)
    elif interactive_env:
        output_dir = _ask_output_dir()
    else:
        output_dir = os.getcwd()

    # ── 输出文件名：参数已指定 → 直接用；交互终端 → 询问；非交互 → 时间戳默认 ──
    default_base = _default_base_name(args.mode, query, journal)
    if args.filename:
        base = args.filename
    elif interactive_env:
        base = _ask_filename(default_base)
    else:
        base = default_base

    # ── 保存信息表格（按优先级）─────────────────────────────────
    saved_paths = []
    if priority != "pdf-only":
        saved_paths = _save_results_always(scraper, results, base, output_dir, fmt)
    else:
        print("\n[信息表格] 按优先级（仅 PDF）：不保存信息表格")

    # ── PDF 下载（按优先级）─────────────────────────────────────
    pdf_count = 0
    if priority == "table":
        print("\n[PDF 下载] 按优先级（仅信息表格）：跳过 PDF 下载")
    else:
        try:
            pdf_count = _pdf_download_fallback(scraper, results, output_dir,
                                               table_saved=(priority != "pdf-only")) or 0
        except Exception as e:
            print(f"  ✗ PDF 下载异常: {e}")

    print(f"\n{'=' * 60}")
    print(_build_outcome_summary(priority, pdf_count, output_dir, saved_paths))
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
