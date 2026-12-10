#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pkg-upgrade-plan.py v1.0 (2026-12-10)
软件升级流程 第 1-3 步：评估必要性 -> 兼容性预审 -> 依赖分组归集。
只读：不改任何 venv，只生成计划。

用法：
  python3 tools/pkg-upgrade-plan.py                 # 生成 plan 并打印摘要
  python3 tools/pkg-upgrade-plan.py --quiet         # 只写文件
  python3 tools/pkg-upgrade-plan.py --check-fresh   # 计划文件是否 <36h（给 rules.json 用）

产出：
  state/work/pkgup/plan-latest.md
  state/work/pkgup/plan-latest.json
  state/work/pkgup/index-cache.json（元数据缓存，6h）
"""
import json, os, re, subprocess, sys, time, datetime
from concurrent.futures import ThreadPoolExecutor

WS = "/home/j/.openclaw/workspace"
OUT = os.path.join(WS, "state/work/pkgup")
CACHE = os.path.join(OUT, "index-cache.json")
REASONS = os.path.join(WS, "state/pkg-reasons.json")
MIRROR = "https://mirrors.aliyun.com/pypi/simple/"
TRUST = "mirrors.aliyun.com"
TTL = 6 * 3600
VENVS = {"asr": "tools/asr-venv", "embed": "tools/embed-venv"}

# 耦合组：同组必须同批升，拆开必错配
GROUPS = {
    "hf-stack": ["huggingface_hub", "httpx", "httpcore2", "httpx2", "filelock", "hf-xet"],
    "cuda-stack": ["onnxruntime", "onnxruntime-gpu", "nvidia-cublas", "nvidia-cuda-nvrtc",
                   "nvidia-cuda-runtime", "nvidia-cudnn-cu12", "nvidia-cudnn-cu13", "nvidia-cufft",
                   "nvidia-curand", "nvidia-cusolver", "nvidia-cusparse", "nvidia-nvjitlink", "nvidia-nvtx"],
    "audio-stack": ["ctranslate2", "av", "faster-whisper"],
    "browser-stack": ["playwright", "pyee"],
}
GROUP_OF = {p: g for g, ps in GROUPS.items() for p in ps}
MANUAL_GROUPS = {"cuda-stack", "hf-stack", "audio-stack", "browser-stack"}
SKIP = {"pip", "setuptools", "wheel", "pkg-resources"}


def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "PIP_CONFIG_FILE": "/dev/null",
                                "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
        return r.returncode, r.stdout + r.stderr
    except Exception as e:
        return 99, str(e)


def load_cache():
    try:
        with open(CACHE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(c):
    os.makedirs(OUT, exist_ok=True)
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, CACHE)


def installed(venv_dir):
    py = os.path.join(WS, venv_dir, "bin/python")
    rc, out = run([py, "-m", "pip", "freeze"], timeout=90)
    d = {}
    if rc != 0:
        return d
    for line in out.splitlines():
        line = line.strip()
        if "==" not in line or line.startswith("-e") or "@" in line:
            continue
        n, v = line.split("==", 1)
        d[n.strip().lower()] = v.strip()
    return d


def latest_of(pkg, cache):
    """返回 (latest, all)。只读 cache，不写；写由主线程统一做。"""
    now = time.time()
    e = cache.get(pkg)
    if e and now - e.get("at", 0) < TTL:
        return e.get("latest"), e.get("all", [])
    py = os.path.join(WS, "tools/asr-venv/bin/python")
    rc, out = run([py, "-m", "pip", "index", "versions", pkg,
                   "-i", MIRROR, "--trusted-host", TRUST], timeout=10)
    if rc != 0:
        return None, []
    latest, vers = None, []
    m = re.search(r"\(([^)]+)\)", out)
    if m:
        latest = m.group(1).strip()
    m2 = re.search(r"Available versions:\s*(.+)", out)
    if m2:
        vers = [x.strip() for x in m2.group(1).split(",") if x.strip()]
    return latest, vers[:5]


def vkey(v):
    parts = re.split(r"[.\-+]", v.strip().lower())
    out = []
    for p in parts[:4]:
        m = re.match(r"^(\d+)", p)
        out.append(int(m.group(1)) if m else 0)
    while len(out) < 4:
        out.append(0)
    return tuple(out)


def classify(old, new):
    a, b = vkey(old), vkey(new)
    if b <= a:
        return None
    if a[0] != b[0]:
        return "major"
    if a[1] != b[1]:
        return "minor"
    return "patch"


def load_reasons():
    try:
        with open(REASONS) as f:
            return json.load(f)
    except Exception:
        return {}


def main():
    md0 = os.path.join(OUT, "plan-latest.md")
    if "--check-fresh" in sys.argv:   # 给 rules.json 用：只查新鲜度，不重算
        age = time.time() - os.path.getmtime(md0) if os.path.exists(md0) else 1e9
        print("PLAN_AGE_MIN=%d" % (age / 60))
        sys.exit(0 if age < 36 * 3600 else 1)
    os.makedirs(OUT, exist_ok=True)
    cache, reasons = load_cache(), load_reasons()
    found = []
    # 先汇总要查的包，再并发查（8 并发、单次 10s），避免串行 80 个包把夜间任务拖死
    todo = []
    for vname, vdir in VENVS.items():
        ins = installed(vdir)
        if not ins:
            continue
        for pkg, cur in sorted(ins.items()):
            if pkg in SKIP:
                continue
            todo.append((vname, pkg, cur))
    uniq = sorted({p for _, p, _ in todo})
    with ThreadPoolExecutor(max_workers=8) as ex:
        got = dict(zip(uniq, ex.map(lambda p: latest_of(p, cache), uniq)))
    now_ts = time.time()
    for p in uniq:
        lt, vers = got.get(p, (None, []))
        if lt:
            cache[p] = {"at": now_ts, "latest": lt, "all": vers}
    for vname, pkg, cur in todo:
            lt, _ = got.get(pkg, (None, []))
            if not lt:
                continue
            kind = classify(cur, lt)
            if not kind:
                continue
            r = reasons.get(pkg, {})
            verdict = r.get("verdict")
            if verdict == "freeze":
                continue
            found.append({"venv": vname, "pkg": pkg, "cur": cur, "new": lt,
                          "kind": kind, "group": GROUP_OF.get(pkg, "single"),
                          "why": r.get("why", ""), "verdict": verdict})
    save_cache(cache)

    # 分组归集 -> 批次
    batches, singles = {}, []
    for it in found:
        if it["group"] != "single":
            batches.setdefault((it["venv"], it["group"]), []).append(it)
    for it in found:
        if it["group"] == "single":
            singles.append(it)

    out_batches = []
    for (venv, g), items in sorted(batches.items()):
        kinds = [i["kind"] for i in items]
        if "major" in kinds or g in MANUAL_GROUPS:
            policy = "manual"
        elif all(k == "patch" for k in kinds):
            policy = "auto"
        else:
            policy = "manual"
        out_batches.append({"venv": venv, "name": g, "policy": policy, "items": items})
    for it in singles:
        policy = "auto" if it["kind"] == "patch" else "manual"
        out_batches.append({"venv": it["venv"], "name": "single:" + it["pkg"],
                            "policy": policy, "items": [it]})

    plan = {"generated": datetime.datetime.now().isoformat(timespec="seconds"),
            "batches": out_batches,
            "auto": [b for b in out_batches if b["policy"] == "auto"],
            "manual": [b for b in out_batches if b["policy"] == "manual"]}

    jp = os.path.join(OUT, "plan-latest.json")
    tmp = jp + ".tmp"
    with open(tmp, "w") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, jp)

    now = datetime.datetime.now().strftime("%F %H:%M")
    L = ["# 软件升级计划  " + now, ""]
    L.append("> 判定口径：补丁级(x.y.z->x.y.z')=低风险可自动；次版本/大版本/耦合组=需批准。"
             "没有「必须升」的理由就不升。")
    L.append("")
    tri = {}
    for it in found:
        tri[it["kind"]] = tri.get(it["kind"], 0) + 1
    L.append("## 一、结论")
    L.append("- 待升条目：%d（补丁 %d / 次版本 %d / 大版本 %d）"
             % (len(found), tri.get("patch", 0), tri.get("minor", 0), tri.get("major", 0)))
    L.append("- 可自动执行批次：%d；需批批次：%d" % (len(plan["auto"]), len(plan["manual"])))
    if not found:
        L.append("- 无待升项，本轮跳过。")
    L.append("")
    L.append("## 二、批次（按 venv 隔离，同组不拆）")
    for b in out_batches:
        tag = "自动" if b["policy"] == "auto" else "待批"
        names = ", ".join("%s %s→%s" % (i["pkg"], i["cur"], i["new"]) for i in b["items"])
        L.append("- [%s] %s / %s（%d 项）：%s" % (tag, b["venv"], b["name"], len(b["items"]), names))
    reasons_used = [i for i in found if i["verdict"] in ("must", "want")]
    if reasons_used:
        L.append("")
        L.append("## 三、有明确理由的条目")
        for i in reasons_used:
            L.append("- %s %s：%s" % (i["pkg"], i["verdict"], i["why"]))
    L.append("")
    L.append("## 四、下一步")
    L.append("- 自动批次：03:40 夜间任务按批执行（快照→--no-deps→freeze diff→冒烟→失败回滚）。")
    L.append("- 待批批次：白天半价窗由果果执行；执行前先看本文件。")
    md = os.path.join(OUT, "plan-latest.md")
    with open(md, "w") as f:
        f.write("\n".join(L) + "\n")

    if "--quiet" not in sys.argv:
        print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
