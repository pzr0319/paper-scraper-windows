"""Paper Scraper 环境自检工具。

用法：
    python scripts/doctor.py
    python scripts/doctor.py --json
    python scripts/doctor.py --skip-network --skip-cookies

本脚本只做只读检查：不安装依赖、不启动 Chrome、不输出任何 Cookie 值。
仅使用 Python 标准库（cdp_scraper 与 browser_cookie3 在对应检查内延迟导入）。
退出码：0 表示必需项全部通过，1 表示缺少必需项。
"""

import argparse
import importlib.util
import json
import os
import platform
import re
import shutil
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SCRIPTS = (
    "sd_scraper.py",
    "sd_scraper_en.py",
    "cdp_scraper.py",
    "cdp_search.py",
    "extract_cookies_cdp.py",
    "informs_scraper.py",
    "informs_scraper_en.py",
    "probe_vpn.py",
)

MODULES = (
    ("curl_cffi", True, "TLS 指纹搜索/PDF 直连（必需）"),
    ("browser_cookie3", True, "从 Chrome 磁盘读取 Cookie（必需）"),
    ("openpyxl", False, "xlsx 导出"),
    ("websocket", False, "CDP 搜索/PDF 与网络检测（cdp_scraper 依赖）"),
    ("playwright", False, "Chrome 策略A/主方法 PDF 下载"),
    ("bs4", False, "INFORMS 页面解析"),
    ("lxml", False, "INFORMS HTML 解析后端"),
)

COOKIE_DOMAINS = (
    ("sciencedirect", ".sciencedirect.com"),
    ("informs", ".pubsonline.informs.org"),
)


def check_python():
    """检查 Python 版本是否 >= 3.8。返回 (ok, 版本字符串)。"""
    ok = sys.version_info >= (3, 8)
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return ok, version


def check_modules():
    """检查依赖模块是否可导入（不真正导入，仅查询 find_spec）。"""
    items = []
    for name, required, purpose in MODULES:
        try:
            ok = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            ok = False
        items.append({
            "name": name,
            "required": required,
            "purpose": purpose,
            "ok": ok,
        })
    return items


def check_scripts(base_dir=None):
    """检查核心脚本是否存在于 base_dir（默认脚本所在目录）。"""
    base_dir = base_dir or BASE_DIR
    return [
        {"name": name, "ok": os.path.isfile(os.path.join(base_dir, name))}
        for name in SCRIPTS
    ]


def check_chrome():
    """查找本机 Chrome 可执行文件。返回 (ok, path)。"""
    candidates = []
    env_bin = os.environ.get("CHROME_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)

    system = platform.system()
    if system == "Windows":
        candidates.extend([
            "C:/Program Files/Google/Chrome/Application/chrome.exe",
            "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ])
    elif system == "Darwin":
        candidates.extend([
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        ])
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for path in candidates:
        if path and os.path.isfile(path):
            return True, path
    return False, ""


def _probe_cookies():
    """读取 Chrome Cookie 并按站点计数（只统计数量，不读取/输出值）。"""
    try:
        import browser_cookie3
    except ImportError:
        return {
            "available": False,
            "sciencedirect": 0,
            "informs": 0,
            "error": "browser_cookie3 未安装",
        }

    result = {"available": True, "sciencedirect": 0, "informs": 0, "error": ""}
    errors = []
    for key, domain in COOKIE_DOMAINS:
        try:
            jar = browser_cookie3.chrome(domain_name=domain)
            result[key] = len(list(jar))
        except Exception as exc:  # 读取失败（配置缺失、数据库被锁等）
            errors.append(f"{domain}: {exc}")
    if errors:
        result["error"] = "; ".join(errors)
    return result


def check_cookies():
    """检查 Chrome 中 ScienceDirect / INFORMS 的 Cookie 数量。"""
    return _probe_cookies()


def _redact_proxy(value):
    """抹掉代理 URL 中的 user:pass@ 认证信息，避免输出到终端 / JSON。"""
    if not isinstance(value, str) or not value:
        return value
    return re.sub(r"://[^/@]+@", "://***@", value)


def _probe_network():
    """调用 cdp_scraper 的网络探测逻辑（延迟导入，避免顶层加载第三方依赖）。"""
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        import cdp_scraper
        proxy, label, vpn_adapter = cdp_scraper._detect_network_mode(verbose=False)
    except Exception as exc:
        return {
            "proxy": None,
            "label": _redact_proxy(f"检测失败: {exc}"),
            "vpn_adapter": None,
        }

    if label is None:
        label = "未检测到 VPN/代理接口"
    return {
        "proxy": _redact_proxy(proxy),
        "label": _redact_proxy(label),
        "vpn_adapter": vpn_adapter,
    }


def check_network():
    """检测当前网络出口（本地代理 / TUN 网卡 / 无）。"""
    return _probe_network()


def run_checks(base_dir=None, check_network=True, check_cookies=True):
    """执行全部检查并返回结构化结果。"""
    base_dir = base_dir or BASE_DIR

    python_ok, py_ver = check_python()
    modules = check_modules()
    scripts = check_scripts(base_dir)

    missing_required = [m["name"] for m in modules if m["required"] and not m["ok"]]
    missing_optional = [m["name"] for m in modules if not m["required"] and not m["ok"]]

    scripts_ok = all(s["ok"] for s in scripts)
    chrome_ok, chrome_path = check_chrome()

    ok = bool(python_ok and not missing_required and scripts_ok and chrome_ok)

    return {
        "ok": ok,
        "python": {"ok": python_ok, "version": py_ver},
        "modules": modules,
        "scripts": scripts,
        "chrome": {"ok": chrome_ok, "path": chrome_path},
        "network": _probe_network() if check_network else None,
        "cookies": _probe_cookies() if check_cookies else None,
        "missing_required": missing_required,
        "missing_optional": missing_optional,
    }


def format_report(result):
    """把 run_checks() 的结果格式化为给使用者看的文本报告。"""
    lines = ["Paper Scraper 环境自检"]

    py = result.get("python") or {}
    version = py.get("version", "")
    if py.get("ok"):
        lines.append(f"[OK] Python {version}")
    else:
        lines.append(f"[MISSING] Python {version}（需要 Python 3.8 或更高版本）")

    for mod in result.get("modules") or []:
        name = mod["name"]
        purpose = mod["purpose"]
        if mod["required"]:
            if mod["ok"]:
                lines.append(f"[OK] 依赖 {name}")
            else:
                lines.append(f"[MISSING] 依赖 {name}（必需：{purpose}）")
        else:
            if mod["ok"]:
                lines.append(f"[OK] 可选依赖 {name}")
            else:
                lines.append(f"[WARN] 可选依赖 {name} 未安装（{purpose}）")

    for script in result.get("scripts") or []:
        name = script["name"]
        if script["ok"]:
            lines.append(f"[OK] 脚本 {name}")
        else:
            lines.append(f"[MISSING] 脚本 {name}")

    chrome = result.get("chrome") or {}
    if chrome.get("ok"):
        lines.append(f"[OK] Chrome: {chrome.get('path', '')}")
    else:
        lines.append("[MISSING] 未找到 Chrome")

    network = result.get("network")
    if network is not None:
        lines.append(f"[INFO] 网络：{network.get('label', '')}")

    cookies = result.get("cookies")
    if cookies is not None:
        lines.append(
            f"[INFO] Chrome Cookie：ScienceDirect {cookies.get('sciencedirect', 0)} 个"
            f" / INFORMS {cookies.get('informs', 0)} 个"
        )
        if cookies.get("error"):
            lines.append(f"[WARN] Chrome Cookie 检测提示：{cookies['error']}")

    if result.get("ok"):
        lines.append("结论：环境可用")
    else:
        lines.append("结论：缺少必需项，请先运行 python scripts/setup_env.py")

    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Paper Scraper 环境自检")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    parser.add_argument("--skip-network", action="store_true", help="跳过网络环境检测")
    parser.add_argument("--skip-cookies", action="store_true", help="跳过 Chrome Cookie 检测")
    args = parser.parse_args(argv)

    # 避免粗体/特殊字符在非 UTF-8 控制台（如 GBK）触发编码错误
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass

    result = run_checks(
        check_network=not args.skip_network,
        check_cookies=not args.skip_cookies,
    )

    if args.json:
        # ensure_ascii=True 让 JSON 在管道 / GBK 终端下也只输出纯 ASCII 字节，
        # 任何 UTF-8 消费者与 json.loads 都能稳定解析。
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        print(format_report(result))

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
