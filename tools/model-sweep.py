#!/usr/bin/env python3
"""模型日检：把 B 机上可能有用的本地模型每天轮测一遍（零 token）。

- 发现：GET /api/tags 取当前模型清单
- 挑选：跳过 embed/rerank；从未测过或距上次 >20 小时的排前面，最多 20 个
- 实测：调 tools/bench-suite-b.py（速度/预填充/显存/中文/视觉，热态 128 token）
- 汇总：state/work/model-sweep-latest.md + .jsonl；有新模型或失败才推飞书
用法：python3 tools/model-sweep.py [--dry] [--force 模型名]
"""
import json, os, subprocess, sys, time, urllib.request

WS = "/home/j/.openclaw/workspace"
BASE = os.environ.get("OLLAMA_BASE", "http://192.168.1.107:11434")
JSONL = os.path.join(WS, "state/work/bench-b-results.jsonl")
LOG = os.path.join(WS, "state/work/model-sweep.jsonl")
LATEST = os.path.join(WS, "state/work/model-sweep-latest.md")
SUITE = os.path.join(WS, "tools/bench-suite-b.py")
SKIP = ("embed", "rerank", "bge", "minilm")
MAX_PER_RUN = 20
STALE_H = 20


def tags():
    with urllib.request.urlopen(BASE + "/api/tags", timeout=20) as r:
        return [m["name"] for m in json.loads(r.read().decode()).get("models", [])]


def last_tested():
    seen = {}
    if not os.path.exists(JSONL):
        return seen
    for line in open(JSONL, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        seen[r.get("model")] = max(seen.get(r.get("model"), ""), r.get("at", ""))
    return seen


def unload_others(keep):
    """测前卸掉别的模型：B 显存小、内存也紧，残留大模型会把加载拖到分钟级。"""
    try:
        with urllib.request.urlopen(BASE + "/api/ps", timeout=15) as r:
            loaded = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
        for name in loaded:
            if name == keep:
                continue
            req = urllib.request.Request(BASE + "/api/generate",
                                         data=json.dumps({"model": name, "keep_alive": 0}).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req, timeout=30).read()
            except Exception:
                pass
    except Exception:
        pass


def run_one(model):
    t0 = time.time()
    unload_others(model)
    try:
        p = subprocess.run([sys.executable, SUITE, model],
                           cwd=WS, capture_output=True, text=True, timeout=1200,
                           env={**os.environ, "OLLAMA_BASE": BASE, "THINK_OFF": "1"})
        out = (p.stdout or "").strip().splitlines()
        row = json.loads(out[-1]) if out else {"ok": False, "error": "no output rc=%s %s" % (p.returncode, (p.stderr or "")[-120:])}
    except subprocess.TimeoutExpired:
        row = {"ok": False, "error": "timeout 1200s"}
    except Exception as e:
        row = {"ok": False, "error": str(e)[:160]}
    row.setdefault("model", model)
    row["sweep_s"] = round(time.time() - t0, 1)
    return row


def main():
    dry = "--dry" in sys.argv
    force = sys.argv[sys.argv.index("--force") + 1] if "--force" in sys.argv else None
    try:
        names = tags()
    except Exception as e:
        msg = "model-sweep: B 不可达（%s）" % str(e)[:80]
        open(LATEST, "w").write("# 模型日检\n\n" + time.strftime("%F %T ") + msg + "\n")
        print(msg)
        return 0
    last = last_tested()
    now = time.time()

    def age_h(m):
        t = last.get(m)
        if not t:
            return 1e9
        try:
            return (now - time.mktime(time.strptime(t, "%Y-%m-%d %H:%M:%S"))) / 3600
        except Exception:
            return 1e9

    if force:
        todo = [force]
    else:
        cand = [m for m in names if not any(s in m.lower() for s in SKIP)]
        cand = [m for m in cand if age_h(m) > STALE_H]
        todo = sorted(cand, key=age_h, reverse=True)[:MAX_PER_RUN]
    if dry:
        print(json.dumps({"pending": todo, "total": len(names)}, ensure_ascii=False, indent=1))
        return 0

    results, new_models, failed = [], [], []
    for m in todo:
        is_new = m not in last
        row = run_one(m)
        results.append(row)
        if is_new:
            new_models.append(m)
        if not row.get("ok"):
            failed.append(m)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    subprocess.run([sys.executable, SUITE], cwd=WS, capture_output=True,
                   env={**os.environ, "OLLAMA_BASE": BASE})

    lines = ["# 模型日检 %s" % time.strftime("%F %T"),
             "", "轮测 %d 个（B 机共 %d 个），新模型 %d 个，失败 %d 个" % (len(todo), len(names), len(new_models), len(failed)), ""]
    for r in results:
        if r.get("ok"):
            gpu_note = ""
            if not r.get("vram_gb"):
                gpu_note = "　⚠ 未上 GPU（纯 CPU 回退）"
            lines.append("- %s：%s tok/s，预填充 %s，RAM %sG，视觉 %s%s" % (
                r.get("model"), r.get("gen_tps"), r.get("prefill_tps"), r.get("total_gb"),
                (r.get("vision") or "-")[:30], gpu_note))
        else:
            lines.append("- %s：失败 %s" % (r.get("model"), (r.get("error") or "")[:80]))
    open(LATEST, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    gpu_off = bool(results) and all((not r.get("vram_gb")) for r in results if r.get("ok"))
    if gpu_off:
        lines.append("")
        lines.append("⚠ 本轮全部模型 size_vram=0：ollama 在纯 CPU 跑，GPU 没吃到（查版本/驱动）")
    if new_models or failed or gpu_off or os.environ.get("SWEEP_NOTIFY") == "1":
        parts = []
        if new_models:
            parts.append("新测 %d 个：%s" % (len(new_models), "、".join(new_models[:4])))
        if not new_models and not failed:
            parts.append("轮测 %d 个均已达标/无新增" % len(todo))
        if gpu_off:
            parts.append("⚠ 全部未上 GPU（CPU 回退）")
        if failed:
            parts.append("失败 %d 个：%s" % (len(failed), "、".join(failed[:3])))
        msg = "🧪 模型日检｜" + "；".join(parts) + "。台账 state/work/model-bench-b.md"
        subprocess.run(["bash", os.path.join(WS, "tools/notify.sh"), msg], timeout=60)
    print(json.dumps({"tested": len(todo), "new": new_models, "failed": failed}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
