"""Paper Scraper 环境安装引导工具。

用法（在 Skill 根目录下）：
    python scripts/setup_env.py
    python scripts/setup_env.py --dry-run
    python scripts/setup_env.py --yes
    python scripts/setup_env.py --no-playwright

只安装缺少的 Python 依赖（通过当前 Python 的 pip），不安装 Chrome、不修改 Cookie。
"""

import argparse
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REQ_PATH = os.path.join(os.path.dirname(BASE_DIR), "requirements.txt")

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import doctor  # noqa: E402

TIP = "提示：Playwright 只需 pip install playwright，无需 playwright install chromium（脚本连接已启动的 Chrome 调试端口）。"


def build_install_commands(check_result, include_playwright=True, req_path=None):
    """根据自检结果生成安装命令列表。"""
    cmds = []
    missing_any = bool(check_result.get("missing_required")) or bool(check_result.get("missing_optional"))
    if missing_any:
        cmds.append([sys.executable, "-m", "pip", "install", "-r", req_path or REQ_PATH])
    if include_playwright and "playwright" in check_result.get("missing_optional", []):
        cmds.append([sys.executable, "-m", "pip", "install", "playwright"])
    return cmds


def main(argv=None):
    parser = argparse.ArgumentParser(description="Paper Scraper 依赖安装引导")
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的命令，不实际安装")
    parser.add_argument("--yes", action="store_true", help="跳过确认，直接安装")
    parser.add_argument("--no-playwright", action="store_true", help="不为 Playwright 单独执行安装")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass

    res = doctor.run_checks(check_network=False, check_cookies=False)
    cmds = build_install_commands(res, include_playwright=not args.no_playwright)

    if not cmds:
        print("依赖已齐全，无需安装。")
        return 0 if res.get("ok") else 1

    print("将执行以下命令：")
    for cmd in cmds:
        print("  " + " ".join(cmd))

    if args.dry_run:
        print(TIP)
        return 0

    if not args.yes:
        try:
            answer = input("是否继续安装？[Y/n]: ")
        except EOFError:
            answer = "n"
        if answer.strip().lower() in ("n", "no"):
            print("已取消。")
            return 1

    for cmd in cmds:
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"安装失败（退出码 {r.returncode}）：{' '.join(cmd)}")
            return r.returncode

    print("安装完成，重新检查环境…")
    res2 = doctor.run_checks(check_network=False, check_cookies=False)
    print(doctor.format_report(res2))
    print(TIP)
    return 0 if res2.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
