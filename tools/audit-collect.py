#!/usr/bin/env python3
"""统一采集: 模型可用性 / 管家连通性 / key余额 / RPO日历 / 磁盘预测"""
import json, os, re, subprocess, sys, time, datetime

W = "/home/j/.openclaw/workspace"
ST = os.path.join(W, "state")
AUD = os.path.join(ST, "audit")
os.makedirs(AUD, exist_ok=True)
NOW = datetime.datetime.now()

def run(cmd, timeout=90):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or ""), int((time.time()-t0)*1000)
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT", int((time.time()-t0)*1000)
    except Exception as e:
        return 1, str(e), int((time.time()-t0)*1000)

def models():
    out = []
    if os.environ.get("AUD_SKIP_MODELS"):
        prev = {}
        try:
            prev = {m["model"]: m for m in json.load(open(os.path.join(AUD, "collect.json")))["models"]}
        except Exception:
            pass
        for m, role in [("deepseek/deepseek-flash","主力"),("deepseek/deepseek-v4-pro","评审"),("zai/glm-5.3","评审/兜底")]:
            out.append(prev.get(m, {"model": m, "role": role, "ok": True, "ms": 0, "rc": 0, "cached": True}))
        return out
    targets = [
        ("deepseek/deepseek-flash", "主力"),
        ("deepseek/deepseek-v4-pro", "评审"),
        ("zai/glm-5.3", "评审/兜底"),
    ]
    for m, role in targets:
        rc, txt, ms = run("cd %s && timeout 70 openclaw infer model run --agent main --gateway --model %s --prompt 'reply OK only'" % (W, m), 90)
        ok = rc == 0 and "OK" in txt.upper()
        out.append({"model": m, "role": role, "ok": ok, "ms": ms, "rc": rc})
    return out

def agents():
    # 2026-12-19: 实时取 openclaw agents list；失败才回退旧快照，且回退时不把旧路径缺失当缺失
    rc, txt, _ = run("openclaw agents list --json", 60)
    res = []
    try:
        st = min([i for i in (txt.find("["), txt.find("{")) if i >= 0] or [-1])
        data = json.loads(txt[st:])
        items = data if isinstance(data, list) else (data.get("agents") or [])
        for a in items:
            if not isinstance(a, dict):
                continue
            aid = a.get("id") or "?"
            ws = a.get("workspace") or ""
            res.append({"id": aid, "configured": a.get("configured", True),
                        "workspace_ok": (not ws) or os.path.isdir(ws),
                        "model": a.get("model", ""), "source": "live"})
        if res:
            return res
    except Exception:
        pass
    ap = os.path.join(AUD, "agents.json")
    if os.path.exists(ap):
        try:
            raw = json.load(open(ap))
            out = []
            for a in raw:
                ws = a.get("workspace") or ""
                aid = a.get("id")
                alt = os.path.join("/home/j/openclaw-workspaces", aid or "")
                out.append({"id": aid, "configured": True,
                            "workspace_ok": (not ws) or os.path.isdir(ws) or os.path.isdir(alt),
                            "model": a.get("model", ""), "source": "snapshot"})
            return out
        except Exception:
            pass
    return [{"error": "agents list failed", "rc": rc}]

def agent_probe():
    if not os.environ.get("AUD_PROBE_AGENTS"):
        return []
    ap = os.path.join(AUD, "agents.json")
    raw = json.load(open(ap))
    out = []
    for a in raw:
        aid = a.get("id")
        rc, txt, ms = run("timeout 60 openclaw infer model run --agent %s --gateway --model %s --prompt 'reply OK only'" % (aid, a.get("model")), 75)
        out.append({"id": aid, "ok": rc == 0 and "OK" in txt.upper(), "ms": ms})
    return out

def keys():
    rc, txt, _ = run("cd %s && sh tools/ds-balance.sh" % W, 60)
    m = re.search(r"[¥$]\s*([0-9]+(?:\.[0-9]+)?)", txt)
    ds = float(m.group(1)) if m else None
    return {"deepseek_balance": ds, "raw_ok": rc == 0}

def _keep_eh():
    try:
        m = re.search(r"KEEP_EH=(\d+)", open(os.path.join(W, "tools/retention.env")).read())
        if m:
            return max(1, int(m.group(1)))
    except Exception:
        pass
    return 7


def rpo(days=None):
    # 2026-12-19: 检查窗口跟保留份数对齐（E/H 只留 KEEP_EH=7 份，查 14 天会把正常轮转掉的老归档当缺口）
    if not days:
        days = _keep_eh() + 1
    bases = ["/mnt/d/openclaw-backups", "/mnt/e/openclaw-backups", "/mnt/h/openclaw-backups"]
    found = set()
    for base in bases:
        try:
            for n in os.listdir(base):
                low = n.lower()
                if any(x in low for x in (".part", ".bad-9p", ".tmp")) or low.endswith((".sha256", ".meta")):
                    continue
                if "openclaw-backup.tar" not in low:
                    continue
                for d in re.findall(r"(20\d\d)-(\d\d)-(\d\d)", n):
                    found.add("%s-%s-%s" % d)
        except Exception:
            continue
    today = NOW.date()
    # 2026-12-19: 08:00 前当日归档可能仍在写盘，记 pending 不算缺口；只看已完成日（近 days 天）
    start = 0 if NOW.hour >= 8 else 1
    cal = []
    for i in range(start, start + days):
        d = (today - datetime.timedelta(days=i)).isoformat()
        cal.append({"date": d, "ok": d in found})
    gaps = [c["date"] for c in cal if not c["ok"]]
    pending = []
    if start == 1:
        pending = [today.isoformat()]
    return {"days": cal, "gaps": gaps[:7], "pending": pending}

def disk():
    rc, txt, _ = run("df -P / /mnt/e /mnt/h /mnt/d 2>/dev/null", 30)
    rows = []
    for line in txt.splitlines()[1:]:
        f = line.split()
        if len(f) >= 6:
            rows.append({"mount": f[5], "pct": int(f[4].rstrip("%")), "avail": f[3]})
    return rows

def main():
    data = {"ts": NOW.isoformat(timespec="seconds"), "models": models(),
            "agents": agents(), "agent_probe": agent_probe(), "keys": keys(), "rpo": rpo(), "disk": disk()}
    p = os.path.join(AUD, "collect.json")
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    hist = os.path.join(ST, "disk-history.log")
    root = next((r for r in data["disk"] if r["mount"] == "/"), None)
    if root:
        with open(hist, "a") as f:
            f.write("%s %d %s\n" % (NOW.strftime("%Y-%m-%d"), root["pct"], root["avail"]))
    print(json.dumps({"ok": True, "out": p, "models_down": [m["model"] for m in data["models"] if not m["ok"]],
                      "agents": len(data["agents"]), "gaps": data["rpo"]["gaps"],
                      "balance": data["keys"]["deepseek_balance"]}, ensure_ascii=False))

if __name__ == "__main__":
    main()
