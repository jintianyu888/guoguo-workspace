#!/usr/bin/env python3
"""A/B 机 ollama 升级配套自检（R71）。

A 机：NVIDIA，Linux 主包自带 cuda（lib/ollama/cuda_v12|cuda_v13），要求二进制版本=升级台账版本；服务在跑且有模型时还要求 size_vram>0。
B 机：AMD，Windows 主包只带 CUDA，必须叠加同版本 rocm 包；要求版本=台账且 size_vram>0。

离线/服务未启动：SKIP（退出 0，打印 SKIP）。
用法：python3 tools/ollama-rocm-check.py [--quiet]
"""
import json, os, subprocess, sys, urllib.request

HOME = os.path.expanduser("~")
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "work", "ollama-upgrades.jsonl")
A_BIN = os.path.join(HOME, ".local", "ollama", "bin", "ollama")
A_LIB = os.path.join(HOME, ".local", "ollama", "lib", "ollama")
B_BASE = os.environ.get("OLLAMA_BASE", "http://192.168.1.107:11434").rstrip("/")
A_BASE = os.environ.get("OLLAMA_A_BASE", "http://127.0.0.1:11435").rstrip("/")
QUIET = "--quiet" in sys.argv


def log(msg):
    if not QUIET:
        print(msg)


def get(base, path, timeout=6):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


def post(base, payload, timeout=180):
    req = urllib.request.Request(base + path_join("/api/generate"), data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def path_join(p):
    return p


def gpu_ok(base, probe):
    try:
        for m in get(base, "/api/ps").get("models", []):
            if (m.get("size_vram") or 0) > 0:
                return True, m.get("name")
    except Exception:
        pass
    if not probe:
        return False, None
    try:
        post(base, {"model": probe, "prompt": "hi", "stream": False,
                                     "options": {"num_predict": 1}, "keep_alive": "30s"})
        for m in get(base, "/api/ps").get("models", []):
            if (m.get("size_vram") or 0) > 0:
                return True, m.get("name")
    except Exception as e:
        log(f"  探测失败: {e}")
    return False, None


def load_ledger():
    recs = []
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    recs.append(json.loads(line))
    except FileNotFoundError:
        pass
    return recs


def check_ledger(recs, host, ver):
    match = [r for r in recs if r.get("host", "B") == host and str(r.get("version")) == str(ver)]
    if not match:
        log(f"  FAIL {host} 运行版本 {ver} 不在升级台账（升级没登记）")
        return False
    last = sorted(match, key=lambda r: r.get("at", ""))[-1]
    if not last.get("asset_ok", last.get("rocm_asset", False)):
        log(f"  FAIL {host} {ver} 台账没有配套包记录")
        return False
    log(f"  OK {host} 台账：{ver} 配套已登记")
    return True


def check_b(recs):
    try:
        ver = get(B_BASE, "/api/version", 5).get("version")
    except Exception as e:
        log(f"  SKIP B 不可达（{e}）")
        return True
    log(f"B 机 {ver}")
    ok = check_ledger(recs, "B", ver)
    good, name = gpu_ok(B_BASE, os.environ.get("OLLAMA_PROBE_MODEL", "ornith-1.5:9b"))
    if good:
        log(f"  OK GPU 生效（{name}）")
    else:
        log("  FAIL B GPU 未生效（size_vram=0，rocm 没叠上？）")
        ok = False
    return ok


def check_a(recs):
    if not os.path.exists(A_BIN):
        log("  SKIP A 未安装 ollama（无 ~/.local/ollama）")
        return True
    try:
        out = subprocess.run([A_BIN, "--version"], capture_output=True, text=True, timeout=10,
                             env={**os.environ, "OLLAMA_HOST": "127.0.0.1:1"}).stdout
    except Exception as e:
        log(f"  FAIL A 取版本失败（{e}）")
        return False
    ver = ""
    for tok in out.replace("\n", " ").split():
        if tok[:1].isdigit():
            ver = tok
            break
    log(f"A 机 {ver or '?'}")
    ok = check_ledger(recs, "A", ver) if ver else False
    libs = [d for d in ("cuda_v12", "cuda_v13") if os.path.isdir(os.path.join(A_LIB, d))]
    if libs:
        log(f"  OK CUDA 库齐全（{','.join(libs)}）")
    else:
        log("  FAIL A 缺 CUDA 库（lib/ollama/cuda_v1*）")
        ok = False
    try:
        get(A_BASE, "/api/version", 4)
    except Exception:
        log("  SKIP A 服务未启动（版本与库已核）")
        return ok
    probe = os.environ.get("OLLAMA_A_PROBE")
    if not probe:
        probe = "ornith-1.5:9b"
        try:
            names = [m.get("name") for m in get(A_BASE, "/api/tags", 5).get("models", [])]
            if probe not in names:
                nonemb = [n for n in names if n and "embed" not in n]
                probe = "qwen2.5:7b-instruct" if "qwen2.5:7b-instruct" in names else (nonemb[0] if nonemb else None)
        except Exception:
            pass
    good, name = gpu_ok(A_BASE, probe)
    if good:
        log(f"  OK A GPU 生效（{name} size_vram>0）")
    else:
        log("  FAIL A GPU 未生效（size_vram=0）")
        ok = False
    return ok


def main():
    recs = load_ledger()
    ok = True
    for fn in (check_b, check_a):
        try:
            ok = fn(recs) and ok
        except Exception as e:
            log(f"  FAIL 检查异常：{e}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
