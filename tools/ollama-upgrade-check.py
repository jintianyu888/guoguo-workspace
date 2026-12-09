#!/usr/bin/env python3
"""ollama 升级配套校验/登记（R71 配套，A/B 通用）。

用法：
  python3 tools/ollama-upgrade-check.py 0.40.21                     # 默认 Windows：查 base + rocm 两个包
  python3 tools/ollama-upgrade-check.py 0.40.21 --platform linux    # A 机：查 linux-amd64.tar.zst（自带 cuda）
  python3 tools/ollama-upgrade-check.py --record 0.40.21 --host A --dir /home/j/.local/ollama
不变量：升级前确认同版本配套包存在；升级后登记台账，供 tools/ollama-rocm-check.py（R71）复核。
"""
import json, os, sys, urllib.request, datetime

REPO = "ollama/ollama"
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "work", "ollama-upgrades.jsonl")
WIN_ASSETS = ["ollama-windows-amd64.zip", "ollama-windows-amd64-rocm.zip"]
LINUX_ASSETS = ["ollama-linux-amd64.tar.zst"]


def fetch_assets(ver):
    url = f"https://api.github.com/repos/{REPO}/releases/tags/v{ver}"
    req = urllib.request.Request(url, headers={"User-Agent": "ollama-upgrade-check"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode())
    return {a["name"]: a["size"] for a in d.get("assets", [])}


def verify(ver, platform, with_rocm):
    try:
        assets = fetch_assets(ver)
    except Exception as e:
        print(f"FAIL 取不到 v{ver} release：{e}")
        return False
    need = WIN_ASSETS if platform == "win" else LINUX_ASSETS
    if platform == "linux" and with_rocm:
        need = need + ["ollama-linux-amd64-rocm.tar.zst"]
    ok = True
    for a in need:
        if a in assets:
            print(f"OK {a} {assets[a]/1e6:.0f}MB")
        else:
            print(f"FAIL v{ver} 缺少 {a} —— 不能直接升")
            ok = False
    return ok


def record(ver, host, d, note, platform):
    rec = {
        "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": host,
        "version": ver,
        "asset": ("ollama-windows-amd64.zip + rocm" if platform == "win" else "ollama-linux-amd64.tar.zst"),
        "asset_ok": True,
        "rocm_asset": platform == "win",
        "install_dir": d,
        "by": os.environ.get("OPENCLAW_AGENT", "main"),
        "note": note,
    }
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"已登记 {host} {ver} -> {d}")


def main():
    args = sys.argv[1:]
    do_record = "--record" in args
    args = [a for a in args if a != "--record"]
    opts = {"--dir": "", "--note": "", "--host": "B", "--platform": "win"}
    for k in list(opts):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    with_rocm = "--with-rocm" in args
    args = [a for a in args if a != "--with-rocm"]
    if not args:
        print(__doc__)
        return 2
    ver = args[0]
    ok = verify(ver, opts["--platform"], with_rocm)
    if do_record and ok:
        record(ver, opts["--host"], opts["--dir"], opts["--note"], opts["--platform"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
