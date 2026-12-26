#!/usr/bin/env python
"""ScienceDirect Paper Scraper v2.1 — TLS-first, auto-fallback to CDP.

Fallback strategy:
  Cookie: browser_cookie3 from disk (preferred) → CDP real Chrome extraction (incl. session)
  Search: curl_cffi TLS fingerprint (preferred) → CDP real Chrome (when blocked)
  PDF:    Chrome download (Strategy A pdf_url direct first) → in-browser fetch of real PDF bytes → DevTools capture → info table fallback
  Output: launch directory (default) → --output custom path (user-specified has highest priority)
  Network: interactive terminal asks user first (auto-detect is only a default suggestion);
           non-interactive auto-detects VPN/proxy (preferred) → domestic direct
  Ask-first: interactive mode asks login status / cookie source / network / search params /
             download priority / format / output location / filename

Usage:
    python sd_scraper_en.py                                    # Interactive wizard
    python sd_scraper_en.py -m keyword -q "machine learning"   # TLS search
    python sd_scraper_en.py -m keyword -q "ML" --download-pdfs # TLS search + PDF
    python sd_scraper_en.py -m keyword -q "ML" --output ./out  # Custom output

Dependencies: pip install curl_cffi browser-cookie3 openpyxl websocket-client
Prerequisite: Log in to ScienceDirect using institutional account in Chrome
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

# Optional dependencies for PDF download methods (choose fallback chain start)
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

# CDP fallback import (for when curl_cffi gets blocked by Cloudflare JS Challenge)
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


# ── Network mode selection (VPN/proxy first → ask user → domestic direct) ────

_NETWORK_SELECTION = {}  # {"proxy": str|None, "label": str, "mode": "proxy"|"vpn-tun"|"direct"}


def _is_interactive_stdin():
    """Whether stdin is an interactive terminal (TTY). False in Claude/agent environments.

    On Windows, NUL (< /dev/null) is a character device and sys.stdin.isatty() wrongly
    returns True; GetConsoleMode confirms stdin is a real console.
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
    """Determine and cache the network mode for this run.

    Priority:
      1. Explicit CLI choice (--proxy / --network) — already answered by user
      2. Interactive environment (ask_first=True) → ask the user first
         (auto-detection result is only a default suggestion)
      3. Non-interactive → auto-detected VPN/proxy interface (VPN preferred, most convenient)
      4. Not detected and can ask → ask the user
      5. Truly none → domestic direct connection
    Returns {"proxy", "label", "mode"}.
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
                    "label": f"VPN/proxy network — via {p} (confirmed by user)"}
        if choice[0] == "vpn-tun":
            return {"proxy": None, "mode": "vpn-tun",
                    "label": "VPN virtual adapter mode — confirmed by user"}
        return {"proxy": None, "mode": "direct",
                "label": "Domestic direct connection — confirmed by user"}

    if cli_proxy:
        p = cli_proxy.strip()
        if "://" not in p:
            p = "http://" + p
        result = {"proxy": p, "mode": "proxy",
                  "label": f"User-specified VPN/proxy — via {p}"}
    elif cli_network == "direct":
        result = {"proxy": None, "mode": "direct",
                  "label": "Domestic direct connection — user chose no proxy"}
    elif cli_network == "vpn":
        if proxy:
            result = {"proxy": proxy, "mode": "proxy", "label": label}
        else:
            result = {"proxy": None, "mode": "vpn-tun",
                      "label": "VPN mode — user-specified (no HTTP proxy address detected, using system VPN routing)"}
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
                  "label": "Domestic direct connection — no HTTP proxy or VPN virtual adapter detected"}

    _NETWORK_SELECTION.update(result)
    print(f"[Network] {result['label']}")
    return _NETWORK_SELECTION


def _network_proxy():
    """Return the proxy URL selected for this run (None when direct)."""
    if not _NETWORK_SELECTION:
        _select_network()
    return _NETWORK_SELECTION.get("proxy")


def _ask_network_choice():
    """Ask the user which network to use (auto-detection is only a default suggestion)."""
    proxy, label, vpn_adapter = _detect_network_mode(verbose=False)
    print("\n[Network Environment]")
    try:
        if proxy:
            print(f"  Auto-detected: {label}")
            print("  Please confirm the network to use:")
            print(f"    1. Use detected VPN/proxy {proxy} (default)")
            print("    2. Use another VPN/proxy (enter proxy URL)")
            print("    3. VPN TUN adapter mode (no proxy URL needed)")
            print("    4. Domestic direct connection")
            raw = input("  Choose [1-4, default 1]: ").strip() or "1"
            if raw == "2":
                try:
                    addr = input("  Proxy URL (e.g. http://127.0.0.1:7897): ").strip()
                except EOFError:
                    addr = ""
                return ("proxy", addr) if addr else ("proxy", proxy)
            if raw == "3":
                return ("vpn-tun", None)
            if raw == "4":
                return ("direct", None)
            return ("proxy", proxy)
        if vpn_adapter:
            print(f"  Auto-detected: {label}")
            print("  Please confirm the network to use:")
            print("    1. Use detected VPN virtual adapter (default)")
            print("    2. Use a VPN/proxy (enter proxy URL)")
            print("    3. Domestic direct connection")
            raw = input("  Choose [1-3, default 1]: ").strip() or "1"
            if raw == "2":
                try:
                    addr = input("  Proxy URL (e.g. http://127.0.0.1:7897): ").strip()
                except EOFError:
                    addr = ""
                return ("proxy", addr) if addr else ("vpn-tun", None)
            if raw == "3":
                return ("direct", None)
            return ("vpn-tun", None)
        print("  Auto-detection: no VPN/proxy interface detected (no proxy env vars, system proxy or VPN adapter).")
        print("  Please confirm your network environment:")
        print("    1. VPN/proxy (enter proxy URL, e.g. http://127.0.0.1:7897)")
        print("    2. VPN TUN mode (no proxy URL)")
        print("    3. Domestic direct connection (default)")
        raw = input("  Choose [1-3, default 3]: ").strip() or "3"
        if raw == "1":
            try:
                addr = input("  Proxy URL (e.g. http://127.0.0.1:7897): ").strip()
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
    """curl_cffi Session proxy kwargs (inject proxy when selected, else direct)."""
    proxy = _network_proxy()
    return {"proxy": proxy} if proxy else {}


# ── Response status discrimination ────────────────────────────────────────────

def _classify_pdf_response(resp):
    """Classify whether a response is a real PDF using HTTP status/headers/body.

    Returns (is_pdf: bool, reason: str); reason can be printed directly.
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
        return False, f"HTTP {status}: Cloudflare challenge/bot-check page (HTML), not PDF"
    if status in (401, 403):
        return False, f"HTTP {status}: no download permission or institutional login expired"
    if status == 429:
        return False, "HTTP 429: rate limited"
    if status is not None and status >= 400:
        return False, f"HTTP {status}: request failed"
    if "sciencedirect.com" not in final_url and ("login" in final_url.lower()
                                                 or "carsi" in final_url.lower()
                                                 or "idp" in final_url.lower()):
        return False, f"HTTP {status}: redirected to login page, not PDF"
    if body[:4] == b"%PDF" or "application/pdf" in ct:
        return True, f"HTTP {status} · PDF"
    if "text/html" in ct or head.lstrip().startswith((b"<!doctype", b"<html")):
        if any(s in head for s in (b"sign in", b"login", b"log in", b"captcha")):
            return False, f"HTTP {status}: login/challenge page (HTML), not PDF"
        return False, f"HTTP {status}: HTML page returned, not PDF"
    return False, f"HTTP {status}: response is not PDF (Content-Type: {ct[:40] or 'unknown'})"


# ── Cross-platform user wait: signal file mechanism ───────────────────────

def _wait_for_user(prompt_lines, timeout_seconds=600):
    """Wait for user confirmation. Supports interactive (Enter) and non-interactive (signal file)."""
    print(prompt_lines)
    if _is_interactive_stdin():
        try:
            input()
        except EOFError:
            _wait_for_signal_file(timeout_seconds)
    else:
        _wait_for_signal_file(timeout_seconds)


def _wait_for_signal_file(timeout_seconds=600):
    """Poll for scraper_continue.signal in temp directory."""
    signal_path = os.path.join(tempfile.gettempdir(), "scraper_continue.signal")
    if os.path.exists(signal_path):
        try:
            os.remove(signal_path)
        except Exception:
            pass
    print(f"\n  📁 Non-interactive mode — create signal file at:")
    print(f"     {signal_path}")
    print(f"  ⏳ Waiting for signal file... (max {timeout_seconds // 60} min)")
    waited = 0
    interval = 2
    while waited < timeout_seconds:
        if os.path.exists(signal_path):
            print("  ✅ Signal file detected, continuing...")
            try:
                os.remove(signal_path)
            except Exception:
                pass
            return
        time.sleep(interval)
        waited += interval
        if waited % 30 == 0:
            print(f"  ⏳ Waited {waited}s...")
    print("  ⚠️  Timeout reached, continuing anyway...")


# ──────────────────────────────────────────────────────────────────────────────
# DevTools PDF capture (pure websocket-client, no Playwright required)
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

CAPTCHA_SIGNALS = (
    "are you a robot",
    "verify you are human",
    "captcha",
    "robot or human",
    "challenge-platform",
    "cf-browser-verification",
)

# Cloudflare verification pages that need the user to complete manually (or auto-pass)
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

# Fetch the PDF bytes inside the PDF tab's page context (pdf.sciencedirectassets.com).
# The browser has already passed Cloudflare; non-browser clients (curl_cffi) get a
# security-verification HTML page again even with cookies and the correct UA.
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

# Injected before each page load to hide Chrome automation fingerprints
# 不再注入篡改 navigator/window 的隐身脚本：通过调试端口启动的真实 Chrome
# 本身没有自动化标记，覆盖 navigator.plugins/webdriver 会被 Cloudflare
# Turnstile 判定为异常环境，导致验证码不渲染或验证成功后陷入循环。
_STEALTH_JS = "/* no-op */"


def _dt_capture_pdf(ws_url: str, url: str, timeout: int = 35):
    """
    Navigate to url in an existing DevTools tab and capture PDF bytes via
    Network/Fetch interception.
    Returns (bytes | None, note_str).
    note_str starting with "blocked:" means a bot-detection page was hit.
    """
    try:
        import websocket as _ws
    except ImportError:
        return None, "websocket-client not installed"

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
    body_reqs: dict = {}
    fetch_body_reqs: dict = {}
    fetch_meta: dict = {}
    evaluate_reqs: dict = {}
    last_pdf_url = ""
    last_error = ""
    last_http = ""

    try:
        send("Page.enable")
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
                    # Status discrimination: remember non-PDF response HTTP status (403/429/login page etc.)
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
# Core scraper class
# ──────────────────────────────────────────────────────────────────────────────

_SORT_CHOICES = ("relevance", "date", "date-asc")


def _date_sort_key(article):
    """Return a sortable date key (prefer YYYY-MM-DD, fallback to YYYY)."""
    date = str(article.get("date") or "").strip()
    if date:
        return date
    year = str(article.get("year") or "").strip()
    return f"{year}-00-00" if year else ""


def _sort_results(results, sort_by):
    """Deterministic local sort using the user's requested criterion.

    - relevance: keep platform relevance order
    - date: newest first
    - date-asc: oldest first
    """
    if sort_by not in ("date", "date-asc"):
        return results
    reverse = sort_by == "date"
    dated = [r for r in results if _date_sort_key(r)]
    undated = [r for r in results if not _date_sort_key(r)]
    dated.sort(key=_date_sort_key, reverse=reverse)
    return dated + undated


def _reject_unsupported_sort(sort_by):
    """Reject sort criteria unsupported by the ScienceDirect API."""
    if sort_by == "date-asc":
        print("[Error] ScienceDirect's search API does not support sorting by "
              "oldest first (date-asc): only relevance and newest first (date) are supported. "
              "Please use --sort relevance or --sort date.")
        return True
    return False


class ScienceDirectScraper:
    BASE_URL = "https://www.sciencedirect.com"
    SEARCH_API = "https://www.sciencedirect.com/search/api"

    def __init__(self, cookies_file=None, use_browser_cookies=False, delay_range=(2, 5)):
        self.session = curl_requests.Session(impersonate="chrome124", **_proxy_kwargs())
        self.delay_range = delay_range
        self._search_token = None
        self._cookie_dict = {}
        self._session_cookies = {}

        if use_browser_cookies:
            self._load_browser_cookies()
        elif cookies_file:
            self._load_cookies(cookies_file)

    # ── Cookie support ────────────────────────────────────────────────────────

    def _apply_cookie_header(self):
        if self._cookie_dict:
            self.session.headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self._cookie_dict.items()
            )

    def _load_browser_cookies(self):
        """Read sciencedirect.com cookies directly from the local Chrome installation."""
        if not HAS_BROWSER_COOKIE3:
            print("[Error] browser-cookie3 not installed. Run: pip install browser-cookie3")
            return
        try:
            jar = browser_cookie3.chrome(domain_name='.sciencedirect.com')
            for c in jar:
                self._cookie_dict[c.name] = c.value
            if self._cookie_dict:
                self._apply_cookie_header()
                print(f"[Info] Loaded {len(self._cookie_dict)} cookies from Chrome (institutional mode)")
            else:
                print("[Warning] No sciencedirect.com cookies found in Chrome. Please log in via Chrome first.")
        except Exception as e:
            print(f"[Warning] Failed to read Chrome cookies: {e}")
            print("         On macOS, a Keychain permission dialog may appear — click Allow.")

    def _load_cookies(self, cookies_file):
        """Load cookies from a JSON file."""
        if not os.path.exists(cookies_file):
            print(f"[Warning] Cookie file not found: {cookies_file}. Running in guest mode.")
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
        print(f"[Info] Loaded {len(self._cookie_dict)} cookies from file (institutional mode)")

    # ── Internal utilities ────────────────────────────────────────────────────

    def _delay(self):
        time.sleep(random.uniform(*self.delay_range))

    def _fetch_search_token(self, params: dict):
        """
        Fetch the session cookie and searchToken required for the search API.
        Build a clean session but preserve Cloudflare bypass cookies
        (__cf_bm, cf_clearance, etc.) so the request succeeds.
        Institutional cookies (_cookie_dict) are only attached during PDF download.
        """
        url = self.BASE_URL + "/search?" + urlencode(params)

        # Build initial request cookies: keep only Cloudflare bypass cookies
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
                    print(f"  [Warning] Search page blocked by Cloudflare challenge (HTTP {resp.status_code}) → will fall back to CDP search")
                else:
                    print(f"  [Warning] Search page returned HTTP {resp.status_code}")
                return None

            self._session_cookies = {}
            for k, v in resp.headers.items():
                if k.lower() == "set-cookie":
                    part = v.split(";")[0]
                    if "=" in part:
                        name, val = part.split("=", 1)
                        self._session_cookies[name.strip()] = val.strip()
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
                    print("  [Warning] Search page returned Cloudflare challenge (no searchToken) → will fall back to CDP search")
                else:
                    print("  [Warning] searchToken not found (HTTP 200 but unexpected page)")
                return None
        except Exception as e:
            print(f"  [Network error] {e}")
            return None

    def _search(self, params: dict, max_count: int = 100):
        """
        Two-step search:
        Step 1: Fetch search page HTML → get csrf_token cookie + searchToken
        Step 2: Call /search/api with token, paginating as needed
        """
        results = []
        offset = 0
        per_page = 25
        total_known = None

        # Reject sort criteria not supported by the platform API (explain, never substitute)
        if _reject_unsupported_sort(params.get("sortBy", "relevance")):
            return results

        token_params = {k: v for k, v in params.items()}
        token_params["offset"] = 0
        token_params["show"] = per_page
        token = self._fetch_search_token(token_params)
        if not token:
            print("  [Error] Could not obtain search token. Check network or cookies.")
            return results

        self._delay()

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
                        print("  [Error] Token invalid after multiple refreshes. Stopping.")
                        break
                    _token_retries += 1
                    wait = 5 * _token_retries
                    print(f"  [Info] Token expired. Waiting {wait}s then refreshing...")
                    time.sleep(wait)
                    token_params["offset"] = offset
                    token = self._fetch_search_token(token_params)
                    if not token:
                        print("  [Error] Could not refresh token.")
                        break
                    continue
                if resp.status_code == 429:
                    print("  [Rate limit] Too many requests. Waiting 30s...")
                    time.sleep(30)
                    continue
                if resp.status_code != 200:
                    print(f"  [HTTP {resp.status_code}] API request failed")
                    break
                _token_retries = 0
                data = resp.json()
            except json.JSONDecodeError:
                print("  [Error] Response is not JSON — possible bot detection")
                break
            except Exception as e:
                print(f"  [Network error] {e}")
                break

            items = data.get("searchResults", [])
            if total_known is None:
                total_known = int(data.get("resultsFound", data.get("totalResults", 0)))
                actual_max = min(max_count, total_known) if total_known else max_count
                if total_known:
                    print(f"  Found {total_known} results. Planning to fetch {actual_max}.")
                else:
                    print(f"  Page returned {len(items)} results.")

            if not items:
                if total_known == 0:
                    print("  No matching results.")
                else:
                    print("  No more results.")
                break

            for item in items:
                if len(results) >= max_count:
                    break
                article = self._parse_article(item)
                results.append(article)
                idx = len(results)
                actual_max = min(max_count, total_known or max_count)
                title_preview = (article["title"] or "(no title)")[:60]
                print(f"  [{idx}/{actual_max}] {title_preview}")

            offset += per_page
            if total_known and offset >= total_known:
                break
            if len(results) >= max_count:
                break

            self._delay()

        return _sort_results(results, params.get("sortBy", "relevance"))

    def _parse_article(self, item: dict) -> dict:
        """Parse a single search result item."""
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

        sort_date = item.get("sortDate", "")
        date_str = sort_date[:10] if sort_date else ""
        year = date_str[:4] if date_str else ""

        volume_issue = item.get("volumeIssue", "")
        volume = volume_issue.replace("Volume ", "").strip() if volume_issue else ""

        pdf_info = item.get("pdf", {}) or {}
        pdf_link = pdf_info.get("downloadLink", "")
        if pdf_link and not pdf_link.startswith("http"):
            pdf_link = self.BASE_URL + pdf_link
        pii = item.get("pii", "")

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

    # ── Search modes ──────────────────────────────────────────────────────────

    def search_by_keyword(self, query, count=100, sort_by="relevance",
                          date_range=None, article_type=None):
        """Search by keyword (supports Boolean operators AND / OR / NOT)."""
        print(f"\n[Keyword Search]  Query: {query}")
        params = {"qs": query, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        if article_type:
            params["articleTypes"] = article_type
        return self._search(params, max_count=count)

    def search_by_journal(self, journal_name, count=100, sort_by="date",
                          date_range=None):
        """Browse a journal by name."""
        print(f"\n[Journal Browse]  Journal: {journal_name}")
        params = {"pub": journal_name, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_by_journal_keyword(self, journal_name, query, count=100,
                                  sort_by="relevance", date_range=None):
        """Search by keyword within a specific journal."""
        print(f"\n[Journal + Keyword]  Journal: {journal_name}  Query: {query}")
        params = {"pub": journal_name, "qs": query, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_by_author(self, author_name, count=100, sort_by="date"):
        """Search by author name."""
        print(f"\n[Author Search]  Author: {author_name}")
        params = {"au": author_name, "sortBy": sort_by}
        return self._search(params, max_count=count)

    def search_by_issn(self, issn, count=100, sort_by="date", date_range=None):
        """Search by journal ISSN."""
        print(f"\n[ISSN Search]  ISSN: {issn}")
        params = {"issn": issn, "sortBy": sort_by}
        if date_range:
            params["date"] = date_range
        return self._search(params, max_count=count)

    def search_advanced(self, query=None, journal=None, author=None,
                        issn=None, date_range=None, article_type=None,
                        open_access_only=False, count=100, sort_by="relevance"):
        """Advanced search: combine multiple criteria."""
        print("\n[Advanced Search]")
        params = {"sortBy": sort_by}
        if query:
            params["qs"] = query;       print(f"  Keyword:      {query}")
        if journal:
            params["pub"] = journal;    print(f"  Journal:      {journal}")
        if author:
            params["au"] = author;      print(f"  Author:       {author}")
        if issn:
            params["issn"] = issn;      print(f"  ISSN:         {issn}")
        if date_range:
            params["date"] = date_range; print(f"  Date range:   {date_range}")
        if article_type:
            params["articleTypes"] = article_type; print(f"  Article type: {article_type}")
        if open_access_only:
            params["openAccess"] = "true"; print("  Open access only: Yes")
        return self._search(params, max_count=count)

    # ── Save results ──────────────────────────────────────────────────────────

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
        print(f"\n[CSV] Saved → {path}  ({len(results)} papers)")
        return path

    def save_to_json(self, results, filename, output_dir):
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"[JSON] Saved → {path}  ({len(results)} papers)")
        return path

    def save_to_xlsx(self, results, filename, output_dir):
        if not HAS_OPENPYXL:
            print("[Warning] openpyxl not installed. Falling back to CSV.")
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
        print(f"[XLSX] Saved → {path}  ({len(results)} papers)")
        return path

    @staticmethod
    def _make_pdf_filename(idx, article):
        """Generate filename: {index}_{first_author_surname}_{year}_{title}.pdf"""
        authors = article.get("authors", "")
        first_author = (authors.split(";")[0].strip().split()[-1]
                        if authors else "Unknown")
        year = article.get("year", "")
        safe_title = re.sub(r'[\\/*?:"<>|]', "", article.get("title", ""))[:60].strip()
        return f"{idx:03d}_{first_author}_{year}_{safe_title}.pdf"

    # ── PDF download helpers ──────────────────────────────────────────────────

    def _get_cookies_via_cdp(self, ctx):
        """Extract all relevant cookies from a CDP Chrome context."""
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
        """Read persisted cookies from disk (fallback; lacks session cookies)."""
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
            print(f"  [Warning] Failed to read Chrome cookies: {e}")
            return {}, ""

    def _ensure_cookies_with_cdp(self):
        """
        Visit ScienceDirect via CDP Chrome to obtain complete cookies (incl. session).
        Returns (cookie_header_str, needs_login).
        Falls back to browser_cookie3 if CDP is unavailable.
        On success, stores cookies in self._cookie_dict and applies them to the session.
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
            print("  Debug port not ready, trying to launch Chrome…")
            self._launch_chrome_with_debug()

        if not self._is_chrome_debug_ready():
            print("  [Warning] Could not start debug Chrome; using disk cookies (may lack session info)")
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

            # Open only ONE ScienceDirect page for the verification / access check.
            # Two concurrent verification pages overwrite each other's clearance
            # cookies and cause an endless "please wait..." loop after captcha success.
            needs_login = not self._check_sd_access(ctx)

            d, cookie_header = self._get_cookies_via_cdp(ctx)
            if d:
                self._cookie_dict.update(d)
                self._apply_cookie_header()
            return cookie_header, needs_login

    # ── DevTools PDF download (primary method, no Playwright required) ────────

    def download_pdfs_devtools(self, results, output_dir, debug_port=9222):
        """
        Download PDFs via Chrome DevTools Protocol (pure websocket-client).

        How it works:
        1. Connect to a running Chrome debug instance (port 9222)
        2. For each paper, open the pdfft URL in a persistent tab
        3. Intercept PDF response bytes via Network/Fetch DevTools events
        4. Write directly to disk — no Save dialog, no Playwright dependency

        Prerequisite: Chrome must be logged in via your institutional account
        (CARSI / university SSO) on ScienceDirect.
        """
        try:
            import websocket
        except ImportError:
            print("[Error] websocket-client required: pip install websocket-client")
            return

        from urllib.request import Request as _Req, urlopen as _urlopen
        from urllib.parse import quote as _quote

        pdf_dir = os.path.join(output_dir, "pdfs")
        os.makedirs(pdf_dir, exist_ok=True)
        total = len(results)
        success = skip = fail = existing = 0

        print(f"\n[DevTools PDF Download]  {total} papers → {pdf_dir}")

        chrome_was_fresh = not self._is_chrome_debug_ready()
        if chrome_was_fresh:
            print("  Debug port not ready. Launching Chrome automatically...")
            self._launch_chrome_with_debug()
            if not self._is_chrome_debug_ready():
                print("[Error] Chrome debug port unavailable. PDF download aborted.")
                return
        else:
            print("  Chrome debug port detected ✓")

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
            print("  Please log in with your institutional account in Chrome:")
            print("  1. Open any ScienceDirect article")
            print("  2. Click 'View PDF' → log in via your university (SSO/CARSI)")
            print("  3. Confirm the PDF is visible (not a login page)")
            print("  4. Return here and press Enter to continue")
            print("=" * 60)
            _wait_for_user(
                "  >>> Please log in with your institutional account in Chrome\n"
                "  >>> Non-interactive mode: create scraper_continue.signal in %TEMP%"
            )

        def _check_institutional_access(pii: str) -> bool:
            """Returns True if institutional download access is confirmed."""
            test_pdf_url = f"{self.BASE_URL}/science/article/pii/{pii}/pdfft"
            tab = None
            try:
                tab = open_tab(test_pdf_url)
                time.sleep(10)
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
                return "sciencedirectassets.com" in final_url or "pdf" in final_url.lower()
            except Exception as e:
                print(f"  [Warning] Access check error: {e}")
                return False
            finally:
                if tab:
                    close_tab(tab["id"])

        test_pii = next((a["pii"] for a in results if a.get("pii")), None)

        if chrome_was_fresh:
            _prompt_login()

        if test_pii:
            print("  Checking institutional access (navigating to PDF URL)...")
            has_access = _check_institutional_access(test_pii)
            if has_access:
                print("  Institutional access confirmed ✓")
            else:
                print("  Institutional download access not detected.")
                _prompt_login()
                print("  Re-checking access...")
                if _check_institutional_access(test_pii):
                    print("  Institutional access confirmed ✓")
                else:
                    print("  [Warning] Access still not confirmed. Attempting download anyway (may fail).")

        print()

        INTER_MIN         = 12
        INTER_MAX         = 22
        SESSION_BREAK_N   = 8
        SESSION_BREAK_T   = 150
        BLOCK_WAIT_1      = 270
        BLOCK_WAIT_2      = 420

        p_tab = open_tab("about:blank")

        def _tab_navigate(url, wait=5.0):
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
                    print(f"  [{idx}/{total}] Skipped (no PII): {title_short}")
                    skip += 1
                    continue

                filename = self._make_pdf_filename(idx, article)
                filepath = os.path.join(pdf_dir, filename)

                if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                    print(f"  [{idx}/{total}] Already exists, skipping: {filename}")
                    existing += 1
                    continue

                pdf_url = article.get("pdf_url") or ""
                if not pdf_url or "pdfft" not in pdf_url:
                    pdf_url = f"{self.BASE_URL}/science/article/pii/{pii}/pdfft"

                pdf_bytes, note = _fetch_one(pii, pdf_url)

                if pdf_bytes is None and str(note).startswith("blocked:"):
                    note_low = str(note).lower()
                    is_captcha = any(s in note_low for s in CAPTCHA_SIGNALS)

                    if is_captcha:
                        print(f"\n  [{idx}/{total}] CAPTCHA detected — human verification required")
                        print("  ─────────────────────────────────────────────")
                        print("  Please switch to the Chrome window and complete verification:")
                        print("  · Check 'I'm not a robot' or solve the image challenge")
                        print("  · Return here and press Enter to continue")
                        print("  ─────────────────────────────────────────────")
                        _wait_for_user(
                            "  >>> Complete the CAPTCHA verification in Chrome, then continue\n"
                            "  >>> Non-interactive mode: create scraper_continue.signal in %TEMP%"
                        )
                        pdf_bytes, note = _fetch_one(pii, pdf_url)
                    else:
                        print(f"  [{idx}/{total}] Rate limited. Waiting {BLOCK_WAIT_1}s (~{BLOCK_WAIT_1//60} min) before retry...")
                        _tab_navigate("about:blank", wait=2)
                        time.sleep(BLOCK_WAIT_1)
                        pdf_bytes, note = _fetch_one(pii, pdf_url)

                        if pdf_bytes is None and str(note).startswith("blocked:"):
                            print(f"  [{idx}/{total}] Still rate limited. Waiting {BLOCK_WAIT_2}s (~{BLOCK_WAIT_2//60} min)...")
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
                    tag = "Blocked" if is_blocked else "PDF not captured"
                    print(f"  [{idx}/{total}] ✗ {tag}: {title_short[:40]}  ({str(note)[:80]})")
                    fail += 1

                if idx < total:
                    if downloads_since_break >= SESSION_BREAK_N:
                        print(f"  [Throttle] {downloads_since_break} consecutive downloads. Resting {SESSION_BREAK_T}s ...")
                        _tab_navigate("about:blank", wait=2)
                        time.sleep(SESSION_BREAK_T)
                        downloads_since_break = 0
                    else:
                        time.sleep(random.uniform(INTER_MIN, INTER_MAX))
        finally:
            close_tab(p_tab["id"])

        print(f"\n[Done] Success: {success}  Existing: {existing}  Failed: {fail}  Skipped: {skip}")
        return success + existing

    # ── Chrome CDP utilities ──────────────────────────────────────────────────

    if platform.system() == "Windows":
        CHROME_BIN = "C:/Program Files/Google/Chrome/Application/chrome.exe"
    else:
        CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    CHROME_DBG_PROFILE = os.path.join(tempfile.gettempdir(), "chrome_dbg_profile")
    CHROME_DBG_PORT = 9222

    def _is_chrome_debug_ready(self):
        """Check whether the Chrome debug port is available."""
        import urllib.request
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{self.CHROME_DBG_PORT}/json/version", timeout=2)
            return True
        except Exception:
            return False

    def _launch_chrome_with_debug(self):
        """
        Launch Chrome in debug mode:
        1. Copy key browser state from the default Profile to a temp directory
        2. Start Chrome with --user-data-dir + --remote-debugging-port
        3. Wait up to 40s for the debug port to become ready
        Returns the Popen object, or None on failure.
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
            print(f"  Chrome launched (PID {proc.pid}). Waiting for debug port...")
        except FileNotFoundError:
            print(f"  [Error] Chrome not found at: {self.CHROME_BIN}")
            return None

        for i in range(40):
            time.sleep(1)
            if self._is_chrome_debug_ready():
                print(f"  Chrome debug port ready ({i+1}s) ✓")
                return proc
            if (i + 1) % 5 == 0:
                print(f"  Waiting for Chrome... ({i+1}s)")

        print(f"  [Warning] Chrome not ready after 40s. Check log: {log_path}")
        return None

    def open_chrome_for_login(self, target_url=None, keep_page_open=True):
        """Open a debug Chrome window so the user can complete institutional login."""
        target_url = target_url or self.BASE_URL
        if not self._is_chrome_debug_ready():
            print("  Launching debug Chrome...")
            self._launch_chrome_with_debug()

        if not self._is_chrome_debug_ready():
            print(f"\n[Error] Chrome debug port unavailable. Check: {log_path}")
            return False

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("[Error] Playwright required: pip install playwright")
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
            print("  Chrome is open. Please:")
            print("  1. Log in to ScienceDirect via your institutional account")
            print("  2. Confirm you can open a full-text article")
            print("  3. Return here and press Enter to continue")
            print("=" * 60)
            _wait_for_user(
                "  >>> Log in via your institution in the Chrome window\n"
                "  >>> Non-interactive mode: create scraper_continue.signal in %TEMP%"
            )

            if not keep_page_open:
                try:
                    page.close()
                except Exception:
                    pass
        return True

    # ── Playwright-based PDF download (alternative method) ───────────────────

    _STEALTH_SCRIPT = "/* no-op */"

    @staticmethod
    def _page_access_state(page):
        """Classify a Playwright page: ok / challenge / blocked / login / unknown."""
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
        """Pause and let the user complete Cloudflare verification in Chrome (max 3 rounds)."""
        for round_no in range(1, 4):
            label = f" — {context_label}" if context_label else ""
            print(f"\n  [LOCK] Cloudflare human verification detected (round {round_no}/3){label}")
            print("  Please complete the verification MANUALLY in the opened Chrome window")
            print("  (checkbox / image challenge / waiting for redirect).")
            print("  After it passes, press Enter in the terminal to continue.")
            print("  Non-interactive (AI tool): create the signal file as prompted below.")
            _wait_for_user(
                "  >>> After completing human verification, continue\n"
                "  >>> Non-interactive mode: create %TEMP%\\scraper_continue.signal"
            )
            for _ in range(40):
                state = self._page_access_state(page)
                if state != "challenge":
                    return state
                time.sleep(0.5)
        return "challenge"

    def _open_article_for_pdf(self, page, article_url):
        """Load an article page and wait for the View PDF button.

        Returns (ok, reason). Uses domcontentloaded instead of networkidle so a
        Cloudflare verification page cannot hang the navigation until timeout.
        When verification appears, the user completes it manually in Chrome.
        """
        try:
            page.goto(article_url, timeout=30000, wait_until="domcontentloaded")
        except Exception as e:
            return False, f"page load failed: {e}"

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
                        return False, "human verification still failing after 3 rounds"
                    if state == "blocked":
                        return False, "blocked by bot detection (problem providing / access denied)"
                    if state == "login":
                        return False, "institutional login required (redirected to login or abstract only)"
                continue
            if state == "blocked":
                return False, "blocked by bot detection (problem providing / access denied)"
            if state == "login":
                return False, "institutional login required (redirected to login or abstract only)"
            if state == "ok":
                if ok_since is None:
                    ok_since = time.time()
                elif time.time() - ok_since > 15:
                    return False, "no PDF button (no access or non-Elsevier journal)"
            else:
                ok_since = None
            time.sleep(0.5)
        return False, "timed out waiting for the article page (no PDF button)"

    def _fresh_cookie_header(self, ctx):
        """Re-read cookies from the current Chrome context after verification."""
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
        """Get the View PDF link, open it in a new tab and fetch the real PDF bytes in that tab.

        Does not rely on curl_cffi: Cloudflare returns a verification HTML page to non-browser
        requests (even with cookies and UA), while the verified browser can fetch the asset URL
        from inside the PDF tab. Returns (bytes | None, note).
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
            return None, "View PDF link not found"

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
            return None, f"cannot open PDF tab: {e}"
        if not tab_id:
            return None, "cannot create PDF tab"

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
                return None, "PDF tab did not reach the PDF asset URL (verification/login blocked?)"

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
                        return data, f"fetched {len(data):,} bytes in browser"
                    return None, f"browser returned an invalid PDF ({len(data)} bytes)"
                return None, f"in-browser PDF fetch failed: {str(data_obj)[:120]}"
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
        """Open the paper's PDF page in a new tab and leave it open for manual download. Returns (ok, note)."""
        import json as _json
        import urllib.parse
        import urllib.request
        try:
            href = page.eval_on_selector('a[href*="pdfft"]', 'el => el.href') or ""
        except Exception:
            href = ""
        if not href:
            return False, "View PDF link not found"
        debug_base = f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
        try:
            req = urllib.request.Request(
                f"{debug_base}/json/new?{urllib.parse.quote(href, safe=':/?&=%')}",
                method="PUT")
            with urllib.request.urlopen(req, timeout=20) as r:
                tab = _json.loads(r.read())
            if tab.get("id"):
                return True, "opened in a new tab for manual download"
            return False, "cannot create tab"
        except Exception as e:
            return False, f"failed to open manual-download page: {e}"

    def _check_sd_access(self, ctx, test_pii=None):
        """
        Check whether the current Chrome session has institutional full-text access.
        Returns True if access is confirmed.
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
                state = self._wait_manual_verification(check_page, "access check")
            return state == "ok"
        except Exception:
            return False
        finally:
            check_page.close()

    def _wait_for_login(self, ctx, test_pii=None):
        """Prompt the user to complete institutional login in the Chrome window."""
        login_page = ctx.new_page()
        try:
            login_page.add_init_script(self._STEALTH_SCRIPT)
            target = (
                f"{self.BASE_URL}/science/article/pii/{test_pii}"
                if test_pii else self.BASE_URL
            )
            login_page.goto(target, timeout=20000, wait_until="domcontentloaded")
        except Exception:
            pass

        print("\n" + "="*60)
        print("  Chrome may have redirected to your institutional login page.")
        print("  Please complete login in Chrome:")
        print("  · If shown a university login page: enter your credentials")
        print("  · If on ScienceDirect: click Sign in → Access through your institution")
        print("  Return here and press Enter when done.")
        print("="*60)
        _wait_for_user(
            "  >>> Log in through your institution, then press Enter to continue\n"
            "  >>> Non-interactive mode: create scraper_continue.signal in %TEMP%"
        )

        try:
            login_page.close()
        except Exception:
            pass

    def download_pdfs_via_chrome(self, results, output_dir):
        """
        Download PDFs by driving Chrome via CDP + Playwright.
        The script will:
          1. Copy persistent cookies from default Chrome Profile
          2. Launch Chrome in debug mode
          3. Check/prompt for institutional access (one-time)
          4. For each paper: load article page, click View PDF, download via curl_cffi
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("[Error] Playwright required: pip install playwright && playwright install chromium")
            return

        pdf_dir = os.path.join(output_dir, "pdfs")
        os.makedirs(pdf_dir, exist_ok=True)
        total = len(results)
        success = skip = fail = existing = 0
        manual = 0
        manual_items = []

        print(f"\n[Chrome PDF Download]  {total} papers → {pdf_dir}")

        chrome_proc = None
        if not self._is_chrome_debug_ready():
            print("  Debug port not ready. Launching Chrome...")
            chrome_proc = self._launch_chrome_with_debug()
            if not self._is_chrome_debug_ready():
                print("\n[Error] Chrome debug port still unavailable.")
                print(f"  Check log: {os.path.join(tempfile.gettempdir(), 'chrome_debug.log')}")
                return
        else:
            print("  Chrome debug port detected ✓")

        with sync_playwright() as p:
            try:
                browser = p.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{self.CHROME_DBG_PORT}"
                )
            except Exception as e:
                print(f"\n[Error] Failed to connect to Chrome: {e}")
                return

            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            print("  Connected to Chrome ✓")

            test_pii = next((a["pii"] for a in results if a.get("pii")), None)
            print("  Checking institutional access...")
            if not self._check_sd_access(ctx, test_pii):
                self._wait_for_login(ctx)
                if not self._check_sd_access(ctx, test_pii):
                    print("\n[Warning] Institutional access not confirmed. Attempting download anyway.")
                else:
                    print("  Institutional access confirmed ✓")
            else:
                print("  Institutional access confirmed ✓")

            print()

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
                "Accept-Language": "en-US,en;q=0.9",
                "sec-fetch-dest": "document",
                "sec-fetch-mode": "navigate",
            }

            for idx, article in enumerate(results, 1):
                pii = article.get("pii", "")
                title_short = article.get("title", "")[:55]
                if not pii:
                    print(f"  [{idx}/{total}] Skipped (no PII): {title_short}")
                    skip += 1
                    continue

                filename = self._make_pdf_filename(idx, article)
                filepath = os.path.join(pdf_dir, filename)

                if os.path.exists(filepath):
                    print(f"  [{idx}/{total}] Already exists, skipping: {filename}")
                    existing += 1
                    continue

                article_url = f"{self.BASE_URL}/science/article/pii/{pii}"

                # Up to 3 automatic attempts per paper (Strategy A counts as attempt 1); if all fail, open the PDF page for manual download and continue with the next paper
                max_attempts = 3
                attempts_done = 0
                last_reason = ""
                downloaded = False
                page = None

                # Attempt 1: Strategy A — direct HTTP download via search result pdf_url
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
                            print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)  [direct, attempt 1/{max_attempts}]")
                            success += 1
                            downloaded = True
                        else:
                            last_reason = reason
                            print(f"  [{idx}/{total}] attempt 1/{max_attempts} direct failed ({reason}), trying in-browser fetch…")
                    except Exception as e:
                        last_reason = str(e)
                        print(f"  [{idx}/{total}] attempt 1/{max_attempts} direct error ({e}), trying in-browser fetch…")

                # Attempts 2-3 (or 1-3): Strategy B — fetch real PDF bytes in the browser
                while not downloaded and attempts_done < max_attempts:
                    attempts_done += 1
                    try:
                        if page is None or page.is_closed():
                            page = ctx.new_page()
                            page.add_init_script(self._STEALTH_SCRIPT)
                            ok, reason = self._open_article_for_pdf(page, article_url)
                            if not ok:
                                last_reason = reason
                                print(f"  [{idx}/{total}] attempt {attempts_done}/{max_attempts} failed: {reason}: {title_short[:40]}")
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
                            print(f"  [{idx}/{total}] ✓ {filename}  ({size_kb} KB)  [in-browser, attempt {attempts_done}/{max_attempts}]")
                            success += 1
                            downloaded = True
                            break
                        last_reason = note
                        print(f"  [{idx}/{total}] attempt {attempts_done}/{max_attempts} failed: {note}: {title_short[:35]}")
                    except Exception as e:
                        last_reason = str(e)
                        print(f"  [{idx}/{total}] attempt {attempts_done}/{max_attempts} error: {title_short[:35]} ({e})")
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

                # 3 automatic attempts failed: open the PDF page for manual download, then continue with the next paper (no blocking)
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
                    print(f"  [{idx}/{total}] ⚠ automatic download failed {max_attempts} times: {title_short[:40]}")
                    print(f"             -> The paper's PDF page was opened in a new Chrome tab. Please download it manually and save it to: {pdf_dir}")
                    print("             -> The script does NOT wait; continuing with the next paper...")
                else:
                    fail += 1
                    print(f"  [{idx}/{total}] ✗ automatic download failed {max_attempts} times and could not open a manual-download page ({open_note}): {title_short[:35]}")

                if idx < total:
                    time.sleep(random.uniform(2, 4))

        print(f"\n[Done] Success: {success}  Existing: {existing}  Manual: {manual}  Failed: {fail}  Skipped: {skip}")
        if chrome_proc is not None:
            print(f"\n  Note: Debug Chrome is still running (PID {chrome_proc.pid})")
            if platform.system() == "Windows":
                print("  To close it: taskkill /F /IM chrome.exe")
            else:
                print("  To close it: pkill -f 'Google Chrome'")
        if manual:
            print(f"\n  Note: {manual} paper(s) need manual download (their PDF pages were opened in new Chrome tabs — please save them to {pdf_dir}):")
            for i, fn, t in manual_items:
                print(f"     [{i}/{total}] {t}  -> suggested filename: {fn}")
        return success + existing + manual


# ──────────────────────────────────────────────────────────────────────────────
# Fallback strategy: curl_cffi (TLS) → CDP (real Chrome)
# Cookie: browser_cookie3 → CDP Chrome launch
# PDF fails → CSV info table always preserved
# ──────────────────────────────────────────────────────────────────────────────

CDP_PORT = 9222


def _prepare_debug_profile(profile_dir):
    """Copy key browser state from the default Chrome Profile into the debug profile.

    Keeps the institutional login state consistent between the debug Chrome and the
    user's normal Chrome. Shared by `_launch_chrome_with_debug` and
    `_ensure_chrome_for_cdp` so both use the same profile dir (%TEMP%/chrome_dbg_profile).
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

    files_to_copy = (
        "Cookies", "Cookies-journal", "Preferences", "Secure Preferences",
        "History", "Visited Links", "Web Data", "Login Data",
    )
    dirs_to_copy = (
        "Network", "Local Storage", "Session Storage",
        "IndexedDB", "SharedStorage", "WebStorage",
    )

    for fname in files_to_copy:
        src = os.path.join(default_profile, fname)
        dst = os.path.join(tmp_default, fname)
        if os.path.exists(src):
            try:
                shutil.copy2(src, dst)
            except Exception as e:
                print(f"  [Warning] Could not copy {fname}: {e} (continuing)")

    for dname in dirs_to_copy:
        src = os.path.join(default_profile, dname)
        dst = os.path.join(tmp_default, dname)
        if os.path.exists(src):
            try:
                shutil.copytree(src, dst, dirs_exist_ok=True)
            except Exception as e:
                print(f"  [Warning] Could not sync {dname}: {e} (continuing)")
                if "being used by another process" in str(e).lower() or "另一个程序正在使用" in str(e):
                    print("  Hint: Chrome is running and locking the cookie database; "
                          "close Chrome completely and retry, or the debug Chrome will have no login state.")

    # Chrome stores cookie decryption keys in Local State under the User Data root.
    # Copying only Default/ without Local State loses the copied login state.
    local_state_src = os.path.join(os.path.dirname(default_profile), "Local State")
    if os.path.exists(local_state_src):
        try:
            shutil.copy2(local_state_src, os.path.join(profile_dir, "Local State"))
        except Exception as e:
            print(f"  [Warning] Failed to copy Local State: {e} (login state may be lost)")

    for lock in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lf = os.path.join(profile_dir, lock)
        try:
            os.remove(lf)
        except FileNotFoundError:
            pass


def _chrome_debug_ready():
    """Check if Chrome debug port is open."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=3) as r:
            return True
    except Exception:
        return False


def _ensure_chrome_for_cdp():
    """Ensure Chrome debug port is available (unified logged-in chrome_dbg_profile).
    Launch if needed. Returns True/False."""
    if _chrome_debug_ready():
        print("  ✓ Chrome debug port ready")
        return True

    print("  Chrome debug port not open, launching Chrome debug mode…")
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
        _prepare_debug_profile(profile_dir)  # copy default Profile cookies/state (avoid logged-out Chrome)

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
                print("  ✓ Chrome debug mode started")
                return True
        print("  ✗ Chrome launch timed out. Please run manually:")
        print(f"    {chrome} --remote-debugging-port={CDP_PORT}")
        return False
    except Exception as e:
        print(f"  ✗ Failed to launch Chrome: {e}")
        return False


def _save_results_always(scraper, results, base, output_dir, fmt="csv"):
    """Save results table (info table). Returns saved paths."""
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
    """Count valid PDFs under output_dir/pdfs (non-empty and starting with %PDF)."""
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
    """Print PDF download outcome based on actual files on disk; return valid PDF count."""
    n = _count_valid_pdfs(output_dir)
    pdf_dir = os.path.join(output_dir, "pdfs")
    if n:
        print(f"  ✓ PDF download complete: {n} paper(s) in {pdf_dir}")
    else:
        print("  ⚠️  No valid PDF files found (PDF not downloaded)")
    return n


def _build_outcome_summary(priority, pdf_count, output_dir, saved_paths):
    """Build final summary text clearly stating PDF + info table vs info table only."""
    lines = []
    if priority == "table":
        lines.append("Done! Outcome: info table only (PDF download skipped per your priority)")
    elif priority == "pdf-only":
        if pdf_count:
            lines.append(f"Done! Outcome: PDF only, {pdf_count} paper(s) (info table not saved per your priority)")
        else:
            lines.append("Done! Outcome: none (PDF download failed, and info table not saved per your priority)")
    else:
        if pdf_count:
            lines.append(f"Done! Outcome: {pdf_count} PDF(s) + info table")
        else:
            lines.append("Done! Outcome: info table only (no PDF downloaded)")
    lines.append(f"Output directory: {output_dir}")
    if pdf_count:
        lines.append(f"PDF directory: {os.path.join(output_dir, 'pdfs')}")
    if saved_paths:
        lines.append("Info table: " + ", ".join(saved_paths))
    elif priority != "pdf-only":
        lines.append("Info table: not saved")
    return "\n".join(lines)


def _pdf_download_fallback(scraper, results, output_dir, table_saved=True):
    """PDF download fallback chain: PDF first, degrade step by step.

    Order (English version has no `download_pdfs` main method):
      ① download_pdfs_via_chrome  (Strategy A pdf_url direct + Strategy B CDP click)
      ② cdp_download_pdfs         (pure CDP: fetch real bytes inside the PDF tab; ensure logged-in debug Chrome)
      ③ download_pdfs_devtools    (websocket-client response capture)
    Returns number of valid PDFs on disk (0 = no PDF, info table only).
    """
    print("\n[PDF Download]")

    # ① Chrome download (Strategy A direct first + Strategy B CDP click)
    if HAS_PLAYWRIGHT:
        print("  Trying ① Chrome download (Strategy A pdf_url direct first)…")
        try:
            if scraper.download_pdfs_via_chrome(results, output_dir):
                return _report_pdf_outcome(output_dir)
        except Exception as e:
            print(f"  ✗ ① error: {e}")
    else:
        print("  - Skip ①: playwright not installed")

    # ② Pure CDP in-tab fetch (needs cdp_scraper + logged-in debug Chrome)
    if HAS_CDP:
        print("  Trying ② CDP PDF download…")
        try:
            if not _chrome_debug_ready():
                _ensure_chrome_for_cdp()
            if _chrome_debug_ready():
                if cdp_download_pdfs(results, output_dir):
                    return _report_pdf_outcome(output_dir)
            else:
                print("  ✗ ② Could not start Chrome debug mode")
        except Exception as e:
            print(f"  ✗ ② error: {e}")
    else:
        print("  - Skip ②: cdp_scraper.py unavailable")

    # ③ DevTools websocket capture
    if HAS_WEBSOCKET:
        print("  Trying ③ DevTools PDF download…")
        try:
            if scraper.download_pdfs_devtools(results, output_dir):
                return _report_pdf_outcome(output_dir)
        except Exception as e:
            print(f"  ✗ ③ error: {e}")
    else:
        print("  - Skip ③: websocket-client not installed")

    if table_saved:
        print("  ⚠️  All PDF download methods failed: info table only (CSV/XLSX/JSON, see paths above), no PDF downloaded")
    else:
        print("  ⚠️  All PDF download methods failed, and info table was not saved per your priority")
    return 0


# ──────────────────────────────────────────────────────────────────────────────
# Interactive wizard
# ──────────────────────────────────────────────────────────────────────────────

def _input_int(prompt, default):
    raw = input(f"{prompt} [default {default}]: ").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default

def _input_required(prompt):
    """Required input: re-ask on blank so the user always answers what to search for."""
    while True:
        raw = input(f"{prompt}: ").strip()
        if raw:
            return raw
        print("  This field is required; please enter a value.")


def _input_optional(prompt):
    raw = input(f"{prompt} [leave blank to skip]: ").strip()
    return raw if raw else None


# ── Ask the user: login status / cookie source / download settings ───────────

def _ask_login_cookie_choice():
    """Ask the user about login status and cookie source. Returns a dict."""
    print("\n[Login Status & Cookie Source]")
    print("  Please confirm: are you logged in to your institutional account in local Chrome?")
    print("    1. Yes — auto-read cookies (browser_cookie3 from disk preferred)")
    print("    2. Yes — extract via CDP from real Chrome (incl. session cookies)")
    print("    3. Use a manually exported Cookie JSON file")
    print("    4. Not logged in — open Chrome to log in first")
    print("    5. Not logged in — continue as guest (metadata only, usually no PDF)")
    raw = input("  Choose [1-5, default 1]: ").strip() or "1"
    if raw == "2":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": True, "open_login": False}
    if raw == "3":
        path = _input_optional("  Cookie file path (e.g. cookies.json)")
        return {"cookies_file": path, "use_browser_cookies": False,
                "use_cdp_cookies": False, "open_login": False}
    if raw == "4":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": True, "open_login": True}
    if raw == "5":
        return {"cookies_file": None, "use_browser_cookies": False,
                "use_cdp_cookies": False, "open_login": False}
    # 1 / default: logged in, auto-read; if browser_cookie3 missing, use CDP
    if HAS_BROWSER_COOKIE3:
        return {"cookies_file": None, "use_browser_cookies": True,
                "use_cdp_cookies": False, "open_login": False}
    print("  (browser_cookie3 not installed; will extract cookies via CDP instead)")
    return {"cookies_file": None, "use_browser_cookies": False,
            "use_cdp_cookies": True, "open_login": False}


def _ask_cookie_fallback(scraper, reason):
    """When cookie reading fails (interactive), ask the user what to do next.
    Returns False to exit, True to continue."""
    print(f"\n  ⚠️  {reason}")
    print("  Please choose the next step:")
    print("    1. Extract via CDP from Chrome (incl. session cookies, default)")
    print("    2. Use a manual Cookie JSON file")
    print("    3. Continue as guest (metadata only, PDF may fail)")
    print("    4. Exit (check Chrome login status and rerun)")
    try:
        raw = input("  Choose [1-4, default 1]: ").strip() or "1"
    except EOFError:
        return True
    if raw == "1":
        try:
            _, needs_login = scraper._ensure_cookies_with_cdp()
            if scraper._cookie_dict:
                print(f"  ✓ Extracted {len(scraper._cookie_dict)} cookie(s) via CDP (incl. session)")
            else:
                print("  ⚠️  CDP could not extract cookies")
            if needs_login:
                print("  ⚠️  No institutional access detected in Chrome; please log in via Chrome first")
        except Exception as e:
            print(f"  ⚠️  CDP cookie extraction failed: {e}")
        return True
    if raw == "2":
        path = _input_optional("  Cookie file path (e.g. cookies.json)")
        if path:
            scraper._load_cookies(path)
        if not scraper._cookie_dict:
            print("  ⚠️  No valid cookies from that file; continuing without cookies")
        return True
    if raw == "4":
        return False
    print("  → Continuing as guest (metadata only)")
    return True


def _setup_scraper_interactive():
    """Interactive: ask login status → cookie source → create scraper → ask again on failure.
    Returns ScienceDirectScraper, or None if the user chose to exit."""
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
                print(f"  ✓ Extracted {len(scraper._cookie_dict)} cookie(s) via CDP (incl. session)")
            if needs_login:
                print("  ⚠️  No institutional access detected in Chrome; please log in via Chrome first")
            if not scraper._cookie_dict:
                if not _ask_cookie_fallback(scraper, "CDP could not extract valid cookies."):
                    return None
        except Exception as e:
            if not _ask_cookie_fallback(scraper, f"CDP cookie extraction failed: {e}"):
                return None
    elif info["use_browser_cookies"] and not scraper._cookie_dict:
        if not _ask_cookie_fallback(
                scraper, "Could not read valid cookies from Chrome disk (not logged in or browser_cookie3 unavailable)."):
            return None
    elif info["cookies_file"] and not scraper._cookie_dict:
        if not _ask_cookie_fallback(scraper, "Could not read valid cookies from the specified file."):
            return None

    return scraper


def _ask_priority():
    """Ask download priority (PDF-first recommended). Returns 'pdf' | 'table' | 'pdf-only'."""
    print("\n[Download Priority]")
    print("  Our recommended priority: PDF first; if PDF fails/no access, keep the info table (CSV/XLSX/JSON) as fallback.")
    print("    1. Accept recommendation — PDF first, fall back to info table  [default]")
    print("    2. Info table only (skip PDF download)")
    print("    3. My own priority (please describe)")
    try:
        prio_choice = input("  Choose [1/2/3, default 1]: ").strip() or "1"
    except EOFError:
        return "pdf"
    if prio_choice == "2":
        return "table"
    if prio_choice == "3":
        while True:
            try:
                own = input("  Describe your priority (e.g. CSV only / PDF only / table first then PDF): ").strip()
            except EOFError:
                return "pdf"
            low = own.lower().replace(" ", "")
            if any(k in low for k in ("csvonly", "tableonly", "onlycsv", "onlytable",
                                      "no pdf", "nopdf", "only csv", "only table",
                                      "仅csv", "只要表格", "不要pdf")):
                return "table"
            if any(k in low for k in ("pdfonly", "onlypdf", "no table", "notable",
                                      "no csv", "nocsv", "only pdf",
                                      "仅pdf", "只要pdf", "不要表格")):
                return "pdf-only"
            if any(k in low for k in ("table first", "tablefirst", "csv first", "csvfirst",
                                      "先表格", "先csv", "表格优先")):
                return "pdf"
            print("  Unrecognized priority. Please try again (e.g. CSV only / PDF only / table first then PDF)")


def _ask_format():
    """Ask info table format. Returns 'xlsx' | 'csv' | 'json' | 'all'."""
    print("\n[Info Table Format]")
    print("    1. xlsx (Excel, default)")
    print("    2. csv")
    print("    3. json")
    print("    4. all (save xlsx + csv + json)")
    try:
        raw = input("  Choose [1-4, default 1] (or type the format name): ").strip().lower() or "1"
    except EOFError:
        return "xlsx"
    mapping = {"1": "xlsx", "2": "csv", "3": "json", "4": "all"}
    if raw in mapping:
        return mapping[raw]
    if raw in ("xlsx", "csv", "json", "all"):
        return raw
    return "xlsx"


def _ask_output_dir():
    """Ask download location (default = launch cwd; user-specified has highest priority)."""
    default_out = os.getcwd()
    print("\n[Download Location (Output Directory)]")
    print(f"  Default (launch directory): {default_out}")
    try:
        raw = input("  Enter download directory (press Enter for default): ").strip()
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
    """Ask output filename (without extension; default has timestamp)."""
    print("\n[Output Filename]")
    print(f"  Default (timestamped): {default_base}")
    try:
        raw = input("  Custom filename (without extension; press Enter for default): ").strip()
    except EOFError:
        return default_base
    raw = raw.replace("/", "_").replace("\\", "_").strip()
    return raw or default_base


def interactive_mode():
    print("=" * 60)
    print("  ScienceDirect Paper Scraper v2.1")
    print("=" * 60)
    print("\n  Welcome to the interactive wizard! I will ask you a few questions step by step;")
    print("  you do not need to remember any command-line flags.")
    print("  If unsure, press Enter to accept the default (fields marked * are required).\n")

    # ── Network: ask the user first (auto-detection is only a default suggestion) ──
    _select_network(ask=_ask_network_choice, ask_first=True)

    # ── Login status & cookie source: ask the user first ──────────
    scraper = _setup_scraper_interactive()
    if scraper is None:
        print("\nExited (no scraping performed).")
        return

    # ── First ask: what literature are you looking for? (required fields cannot be blank)
    print("\n[What literature are you looking for?] Please answer the search requirements (* = required):")
    print("\n[Search Mode]")
    modes = {
        "1": ("keyword",         "Search by keyword"),
        "2": ("journal",         "Browse by journal name"),
        "3": ("journal_keyword", "Keyword search within a journal"),
        "4": ("author",          "Search by author name"),
        "5": ("issn",            "Search by journal ISSN"),
        "6": ("advanced",        "Advanced search (combine criteria)"),
    }
    for k, (_, desc) in modes.items():
        print(f"  {k}. {desc}")
    while True:
        choice = input("  Choose [1-6]: ").strip()
        if choice in modes:
            break
        print("  Please enter a number between 1 and 6.")
    mode = modes[choice][0]

    # ── Search parameters (required fields cannot be blank) ───────────────────
    print("\n[Search Parameters]")
    query = journal = author = issn = None
    if mode in ("keyword", "journal_keyword"):
        query = _input_required("  * Keywords / topic")
    if mode in ("journal", "journal_keyword"):
        journal = _input_required("  * Journal name")
    if mode == "author":
        author = _input_required("  * Author name")
    if mode == "issn":
        issn = _input_required("  * Journal ISSN")
    if mode == "advanced":
        print("  Enter at least one criterion:")
        while True:
            query   = _input_optional("  Keywords / query")
            journal = _input_optional("  Journal name")
            author  = _input_optional("  Author name")
            issn    = _input_optional("  Journal ISSN")
            if any([query, journal, author, issn]):
                break
            print("  At least one criterion (keywords / journal / author / ISSN) is required.")
    date_range = _input_optional("  Year range (e.g. 2020-2024)")
    print("  Article type: FLA=Full Article  REV=Review  SCO=Short Comm.  (blank=all)")
    article_type = _input_optional("  Article type")
    count      = _input_int("  Max papers to fetch", 50)
    while True:
        sort_raw = input("  Sort by: relevance / date (newest first) [default relevance]: ").strip()
        if sort_raw == "date-asc":
            _reject_unsupported_sort(sort_raw)
            continue
        if sort_raw in ("", "relevance", "date"):
            break
        print("  Please enter relevance or date.")
    sort_by = sort_raw or "relevance"

    # ── Search phase: TLS first → CDP fallback ────────────────────────────────
    print("\n" + "─" * 40)
    print("[Search] TLS fingerprint preferred, auto-fallback to CDP if blocked")
    print("─" * 40)

    # Try TLS search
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

    # TLS failed → CDP fallback
    if not results:
        print("\n  ⚠️  TLS fingerprint search returned 0 results (likely blocked by Cloudflare JS Challenge)")
        print("  Auto-fallback to CDP search (real Chrome window)…")
        if HAS_CDP and _ensure_chrome_for_cdp():
            search_term = query or journal or "machine learning"
            try:
                results = cdp_search(search_term, count, sort_by=sort_by)
                if results:
                    print(f"  ✓ CDP search succeeded, got {len(results)} papers")
            except Exception as e:
                print(f"  ✗ CDP search also failed: {e}")
        else:
            print("  ✗ CDP unavailable — please ensure cdp_scraper.py exists and Chrome is installed")

    if not results:
        print("\nNo results found. Please check:")
        print("  1. Is Chrome logged in to your institutional account?")
        print("  2. Do you need a proxy? (set HTTPS_PROXY environment variable)")
        print("  3. Are the search keywords correct?")
        return

    # ── Download priority: ask the user (user priority has highest priority) ──
    priority = _ask_priority()

    # ── Info table format: ask the user ───────────────────────────
    fmt = _ask_format()

    # ── Download location: ask the user (default = launch cwd) ────
    custom_base = _ask_output_dir()

    # ── Output filename: ask the user (default timestamped) ───────
    base = _ask_filename(_default_base_name(mode, query, journal))
    output_dir = os.path.join(custom_base, base)

    # ── Save info table (per priority) ────────────────────────────────────────
    saved_paths = []
    if priority != "pdf-only":
        print(f"\n[Saving info table] → {output_dir}")
        saved_paths = _save_results_always(scraper, results, base, output_dir, fmt)
    else:
        print("\n[Info table] Per your priority (PDF only): info table will NOT be saved")

    # ── PDF download (per priority) ───────────────────────────────────────────
    pdf_count = 0
    if priority == "table":
        print("\n[PDF Download] Per your priority (info table only): skipping PDF download")
    else:
        try:
            pdf_count = _pdf_download_fallback(scraper, results, output_dir,
                                               table_saved=(priority != "pdf-only")) or 0
        except Exception as e:
            print(f"  ✗ PDF download error: {e}")

    print(f"\n{'=' * 60}")
    print(_build_outcome_summary(priority, pdf_count, output_dir, saved_paths))
    print(f"{'=' * 60}")


# ──────────────────────────────────────────────────────────────────────────────
# CLI entry point
# ──────────────────────────────────────────────────────────────────────────────

def _print_manual_verification_notice():
    """Remind before every run: human verification must be completed manually by the user."""
    print("=" * 60)
    print("  Before you start: ScienceDirect / INFORMS may show a Cloudflare human verification page")
    print("  (e.g. 'Just a moment...', 'Verify you are human', a checkbox or an image challenge).")
    print("  The script cannot pass it automatically - you must complete it yourself")
    print("  in the opened Chrome window. Then press Enter in the terminal (or, in a non-interactive")
    print("  environment, create the scraper_continue.signal file as prompted) to continue.")
    print("=" * 60)


def build_parser():
    parser = argparse.ArgumentParser(
        description="ScienceDirect Paper Scraper v2.1 — TLS-first, auto-fallback CDP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python sd_scraper_en.py --interactive
  python sd_scraper_en.py --open-browser-login
  python sd_scraper_en.py -m keyword -q "machine learning" -n 100 --browser-cookies --format xlsx --download-pdfs
  python sd_scraper_en.py -m journal -j "Energy" -n 50 --browser-cookies --sort date --format xlsx
  python sd_scraper_en.py -m journal_keyword -j "Renewable Energy" -q "solar cell" -n 50 --browser-cookies --download-pdfs
  python sd_scraper_en.py -m author -a "Zhang Wei" -n 30 --browser-cookies --format all
  python sd_scraper_en.py -m advanced -q "deep learning" --date 2021-2024 --type REV -n 50 --browser-cookies --download-pdfs

Fallback strategy:
  Cookies: browser_cookie3 from disk (preferred) → CDP real Chrome extraction (incl. session)
  Search:  curl_cffi TLS fingerprint (preferred) → CDP real Chrome (when JS Challenge blocks)
  PDF:     Chrome download (Strategy A pdf_url direct first) → in-browser fetch of real PDF bytes → DevTools capture → info table fallback
  Output:  launch directory (default) → --output custom path (user-specified has highest priority)
  Network: interactive terminal asks the user first (auto-detect is only a default suggestion);
           non-interactive auto-detects VPN/proxy (preferred) → domestic direct
        """,
    )
    parser.add_argument("--interactive", action="store_true", help="Launch interactive wizard")
    parser.add_argument("--open-browser-login", action="store_true",
                        help="Open Chrome for manual institutional login before scraping")
    parser.add_argument("--login-only", action="store_true",
                        help="Open Chrome for login only, without running a search")
    parser.add_argument("-m", "--mode",
                        choices=["keyword", "journal", "journal_keyword",
                                 "author", "issn", "advanced"],
                        help="Search mode")
    parser.add_argument("-q", "--query",   help="Search keywords (supports AND/OR/NOT)")
    parser.add_argument("-j", "--journal", help="Journal name")
    parser.add_argument("-a", "--author",  help="Author name")
    parser.add_argument("--issn",          help="Journal ISSN")
    parser.add_argument("-n", "--count",   type=int, default=None, help="Max papers to fetch (default 50)")
    parser.add_argument("--date",          help="Year range, e.g. 2020-2024")
    parser.add_argument("--sort",          choices=["relevance", "date", "date-asc"], default=None,
                        help="Sort: relevance (default) / date (newest first) / date-asc (oldest first; not supported by ScienceDirect API, will be rejected)")
    parser.add_argument("--type",  dest="article_type",
                        choices=["FLA", "REV", "SCO", "EDB", "ERR", "COR"],
                        help="Article type: FLA=Full Article / REV=Review / SCO=Short Comm.")
    parser.add_argument("--open-access",   action="store_true", help="Fetch open-access articles only")
    parser.add_argument("--browser-cookies", dest="browser_cookies", action="store_true",
                        help="Auto-read cookies from local Chrome")
    parser.add_argument("--cookies",       help="Path to a cookie JSON file")
    parser.add_argument("--format",        choices=["xlsx", "csv", "json", "all"], default=None,
                        help="Info table format: xlsx (default) / csv / json / all")
    parser.add_argument("--download-pdfs", action="store_true",
                        help="Download PDFs (equivalent to --priority pdf)")
    parser.add_argument("--priority", choices=["pdf", "table", "pdf-only"], default=None,
                        help="Download priority: pdf=PDF first (fallback to info table, default) / table=info table only / pdf-only=PDF only without info table")
    parser.add_argument("--proxy",         help="VPN/proxy URL (e.g. http://127.0.0.1:7897), takes precedence over auto-detect")
    parser.add_argument("--network",       choices=["vpn", "direct"],
                        help="Network mode: vpn=use VPN/proxy / direct=domestic direct")
    parser.add_argument("--output",        help="Output directory (default: current working directory at launch; highest priority)")
    parser.add_argument("--filename",      help="Custom output filename (without extension)")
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
        print("Note: --login-only ignores search parameters and only opens Chrome for login.")
    if args.login_only and not args.open_browser_login:
        args.open_browser_login = True

    if not args.mode and not args.login_only:
        if interactive_env:
            # Interactive terminal without mode → full wizard (asks the user about everything)
            interactive_mode()
        else:
            parser.print_help()
        return

    # ── Network: interactive terminal asks user first; non-interactive auto-detects VPN/proxy ──
    if args.proxy or args.network:
        _select_network(cli_proxy=args.proxy, cli_network=args.network)
    elif interactive_env:
        _select_network(ask=_ask_network_choice, ask_first=True)
    else:
        _select_network()

    # ── Login status / cookie source ────────────────────────────────
    scraper = None
    if args.open_browser_login:
        scraper = ScienceDirectScraper(cookies_file=args.cookies)
        ok = scraper.open_chrome_for_login(keep_page_open=True)
        if not ok:
            return
        if args.login_only:
            print("\nChrome will remain open with your login session.")
            print("Now run your actual scrape command, e.g.:")
            print('python sd_scraper_en.py -m keyword -q "machine learning" -n 20 --browser-cookies --format xlsx --download-pdfs')
            return
        # After login, extract cookies (incl. session) from the debug Chrome
        try:
            _, needs_login = scraper._ensure_cookies_with_cdp()
            if scraper._cookie_dict:
                print(f"  ✓ Extracted {len(scraper._cookie_dict)} cookie(s) via CDP (incl. session)")
            else:
                print("  ⚠️  CDP could not extract cookies; will try to continue")
            if needs_login:
                print("  ⚠️  No institutional access detected in Chrome")
        except Exception as e:
            print(f"  ⚠️  CDP cookie extraction failed: {e}")
    elif args.cookies or args.browser_cookies:
        scraper = ScienceDirectScraper(
            cookies_file=args.cookies,
            use_browser_cookies=args.browser_cookies,
        )
        if not scraper._cookie_dict and args.browser_cookies:
            if interactive_env:
                if not _ask_cookie_fallback(scraper, "Could not read valid cookies."):
                    return
            else:
                # Non-interactive (Claude etc.): most convenient way → auto CDP extraction
                if HAS_BROWSER_COOKIE3:
                    print("  ⚠️  No valid cookies from browser_cookie3; trying CDP extraction…")
                else:
                    print("  ⚠️  browser_cookie3 not installed; trying CDP extraction…")
                try:
                    _, needs_login = scraper._ensure_cookies_with_cdp()
                    if scraper._cookie_dict:
                        print(f"  ✓ Extracted {len(scraper._cookie_dict)} cookie(s) via CDP (incl. session)")
                    else:
                        print("  ⚠️  CDP could not extract cookies; verify Chrome is logged in to your institution")
                    if needs_login:
                        print("  ⚠️  No institutional access detected in Chrome; please log in via Chrome first")
                except Exception as e:
                    print(f"  ⚠️  CDP cookie extraction failed: {e}")
    elif interactive_env:
        scraper = _setup_scraper_interactive()
        if scraper is None:
            print("\nExited (no scraping performed).")
            return
    else:
        # Non-interactive (Claude etc.): most convenient way → auto browser_cookie3, then CDP if empty
        scraper = ScienceDirectScraper(use_browser_cookies=HAS_BROWSER_COOKIE3)
        if not scraper._cookie_dict:
            print("  ⚠️  No valid cookies from Chrome disk; trying CDP extraction…")
            try:
                _, needs_login = scraper._ensure_cookies_with_cdp()
                if scraper._cookie_dict:
                    print(f"  ✓ Extracted {len(scraper._cookie_dict)} cookie(s) via CDP (incl. session)")
                else:
                    print("  ⚠️  CDP could not extract cookies; continuing without cookies")
                if needs_login:
                    print("  ⚠️  No institutional access detected in Chrome")
            except Exception as e:
                print(f"  ⚠️  CDP cookie extraction failed: {e}")

    # ── Search parameters: missing ones are asked first in an interactive terminal ──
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
        print(f"Error: {flag} is required")
        return None

    if args.mode == "keyword":
        query = _need(query, "Search keywords (e.g. machine learning)", "-q")
        if not query:
            return
    elif args.mode == "journal":
        journal = _need(journal, "Journal name (e.g. Energy)", "-j")
        if not journal:
            return
    elif args.mode == "journal_keyword":
        journal = _need(journal, "Journal name (e.g. Energy)", "-j")
        query = _need(query, "Search keywords (e.g. solar cell)", "-q")
        if not journal or not query:
            return
    elif args.mode == "author":
        author = _need(author, "Author name (e.g. Zhang Wei)", "-a")
        if not author:
            return
    elif args.mode == "issn":
        issn = _need(issn, "Journal ISSN (e.g. 0360-5442)", "--issn")
        if not issn:
            return

    if args.count is not None:
        count = args.count
    elif interactive_env:
        count = _input_int("  Max papers to fetch", 50)
    else:
        count = 50

    if args.sort:
        sort_by = args.sort
    elif interactive_env:
        try:
            sort_raw = input("  Sort by: relevance / date [default relevance]: ").strip()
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
            date_range = _input_optional("  Year range (e.g. 2020-2024)")
        except EOFError:
            date_range = None

    article_type = args.article_type
    if article_type is None and interactive_env:
        print("  Article type: FLA=Full Article  REV=Review  SCO=Short Comm.  (blank=all)")
        try:
            article_type = _input_optional("  Article type")
        except EOFError:
            article_type = None

    open_access_only = args.open_access

    # ── Search phase: TLS first → CDP fallback ─────────────────────
    print("[Search] TLS fingerprint preferred, auto-fallback to CDP...")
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

    # TLS failed → CDP fallback
    if not results:
        print("  ⚠️  TLS fingerprint search returned 0 results (likely blocked by Cloudflare JS Challenge)")
        print("  Auto-fallback to CDP search (real Chrome window)…")
        if HAS_CDP and _ensure_chrome_for_cdp():
            search_term = query or journal or "all"
            try:
                results = cdp_search(search_term, count, sort_by=sort_by)
                if results:
                    print(f"  ✓ CDP search succeeded, got {len(results)} papers")
            except Exception as e:
                print(f"  ✗ CDP search also failed: {e}")
        else:
            print("  ✗ CDP unavailable — ensure cdp_scraper.py exists and Chrome is installed")

    if not results:
        print("\nNo results found. Please check:")
        print("  1. Is Chrome logged in to your institutional account?")
        print("  2. Do you need a proxy? (set HTTPS_PROXY env var)")
        print("  3. Are the search keywords correct?")
        return

    # ── Download priority: explicit arg → use; interactive → ask; non-interactive → default ──
    if args.priority is not None:
        priority = args.priority
    elif interactive_env:
        priority = _ask_priority()
    else:
        priority = "pdf"

    # ── Info table format: explicit arg → use; interactive → ask; non-interactive → xlsx ──
    if args.format is not None:
        fmt = args.format
    elif interactive_env:
        fmt = _ask_format()
    else:
        fmt = "xlsx"

    # ── Download location: --output highest priority; interactive → ask; non-interactive → cwd ──
    if args.output:
        output_dir = os.path.abspath(args.output)
    elif interactive_env:
        output_dir = _ask_output_dir()
    else:
        output_dir = os.getcwd()

    # ── Output filename: explicit arg → use; interactive → ask; non-interactive → timestamp default ──
    default_base = _default_base_name(args.mode, query, journal)
    if args.filename:
        base = args.filename
    elif interactive_env:
        base = _ask_filename(default_base)
    else:
        base = default_base

    # ── Save info table (per priority) ─────────────────────────────
    saved_paths = []
    if priority != "pdf-only":
        saved_paths = _save_results_always(scraper, results, base, output_dir, fmt)
    else:
        print("\n[Info table] Per priority (PDF only): info table will NOT be saved")

    # ── PDF download (per priority) ────────────────────────────────
    pdf_count = 0
    if priority == "table":
        print("\n[PDF Download] Per priority (info table only): skipping PDF download")
    else:
        try:
            pdf_count = _pdf_download_fallback(scraper, results, output_dir,
                                               table_saved=(priority != "pdf-only")) or 0
        except Exception as e:
            print(f"  ✗ PDF download error: {e}")

    print(f"\n{'=' * 60}")
    print(_build_outcome_summary(priority, pdf_count, output_dir, saved_paths))
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
