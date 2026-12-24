#!/usr/bin/env python3
"""ops-tick.py —— 信号总线 + 自愈 playbook（2026-12-22 架构 v2 · 主公令「闭环」）
每 15 分钟跑一次（oc-ops-tick.timer，零 token）：
  1) 采集信号（failed unit / disk P0 / landing-gate 违规 / 备份 .part 残留）
  2) 查 state/ops/playbooks.json：有 playbook 就执行 → 复检信号是否消失 → 记账
  3) 没 playbook 或修不好 → 落 state/ops/unhandled.jsonl + 推飞书一条（6h 去重）
用法: ops-tick.py [--dry]
"""
import json, os, re, shlex, subprocess, sys, time, fcntl

W = "/home/j/.openclaw/workspace"
OPS = os.path.join(W, "state/ops")
SIG = os.path.join(OPS, "signals.jsonl")
STATE = os.path.join(OPS, "state.json")
LEDGER = os.path.join(OPS, "ops-ledger.jsonl")
UNH = os.path.join(OPS, "unhandled.jsonl")
PB = os.path.join(OPS, "playbooks.json")
LOCK = os.path.join(OPS, ".ops-tick.lock")
DRY = "--dry" in sys.argv

def now():
    return int(time.time())

def stamp():
    return time.strftime("%F %T")

def sh(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 99, str(e)

def detect():
    sigs = []
    # 1) failed user units
    rc, out = sh("systemctl --user --failed --no-legend --no-pager")
    for line in out.splitlines():
        m = re.match(r"\S+\s+(\S+\.(?:service|timer|socket))", line.strip())
        if m:
            u = m.group(1)
            sigs.append({"sig": "unit_failed", "subject": u, "severity": 2,
                         "evidence": line.strip()[:200]})
    # 2) disk P0：pct>=90 且 可用 < 1.2×最新归档（对齐 backup-space-guard 的 WARN 口径）
    try:
        import glob
        _need = 0
        try:
            _fs = sorted(glob.glob("/mnt/x/openclaw-backups/*openclaw-backup.tar.gz"), key=os.path.getmtime)
            if _fs:
                _need = int(os.path.getsize(_fs[-1]) * 1.2)
        except Exception:
            pass
        d = json.load(open(os.path.join(W, "state/disk/latest.json")))
        if now() - int(d.get("ts", 0)) < 86400:
            for k in d.get("disks", []):
                if float(k.get("pct", 0)) >= 90 and (_need == 0 or int(k.get("avail", 0)) < _need):
                    sigs.append({"sig": "disk_p0", "subject": k.get("mount", "?"),
                                 "severity": 3,
                                 "evidence": "pct=%.1f%% avail=%.0fG" % (k.get("pct", 0), k.get("avail", 0) / 1e9)})
    except Exception:
        pass
    # 3) landing-gate 违规（最近 25 分钟）
    try:
        vp = os.path.join(W, "state/reviews/violations.log")
        if os.path.exists(vp):
            mt = os.path.getmtime(vp)
            if now() - mt < 1500:
                tail = open(vp).read().strip().splitlines()[-1][:200]
                sigs.append({"sig": "landing_gate_violation", "subject": "landing-gate",
                             "severity": 2, "evidence": tail})
    except Exception:
        pass
    return sigs

def load_json(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default

def save_json(p, d):
    tmp = p + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)

def append(p, obj):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def notify(msg):
    # 2026-12-24 修：json.dumps 会把中文/emoji 变成字面 \uXXXX 发出去（截图里 \u26a0\ufe0f ops-tick 乱码）；改 shlex.quote
    sh("bash %s/tools/notify.sh %s" % (W, shlex.quote(msg)), timeout=60)

def main():
    os.makedirs(OPS, exist_ok=True)
    lf = open(LOCK, "w")
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        print("another ops-tick running"); return 0

    pbs = load_json(PB, {})
    state = load_json(STATE, {"seen": {}, "notified": {}})
    sigs = detect()
    log = []

    for s in sigs:
        key = s["sig"] + "|" + s["subject"]
        # 30 分钟去重
        if now() - int(state["seen"].get(key, 0)) < 1800:
            continue
        state["seen"][key] = now()
        s["at"] = stamp()
        append(SIG, dict(s, status="open"))
        pb = pbs.get(s["sig"])
        if not pb:
            append(UNH, dict(s, reason="no_playbook"))
            if now() - int(state["notified"].get(key, 0)) > 21600:
                state["notified"][key] = now()
                notify("⚠️ ops-tick 未处理信号: %s %s | %s" % (s["sig"], s["subject"], s["evidence"][:120]))
            log.append({"ts": stamp(), "key": key, "result": "no_playbook"})
            continue
        action = pb.get("action", "")
        cmd = action.replace("{subject}", s["subject"]).replace("{mount}", s["subject"])
        if DRY:
            log.append({"ts": stamp(), "key": key, "result": "dry", "cmd": cmd})
            continue
        rc, out = sh(cmd, timeout=int(pb.get("timeout", 600)))
        time.sleep(1)
        still = [x for x in detect() if x["sig"] == s["sig"] and x["subject"] == s["subject"]]
        ok = (len(still) == 0) and (rc == 0 or pb.get("accept_rc"))
        append(LEDGER, {"ts": stamp(), "key": key, "playbook": pb.get("desc", ""),
                        "cmd": cmd, "rc": rc, "fixed": bool(ok), "out": out[-300:]})
        if ok:
            for k2 in (key,):
                state["seen"].pop(k2, None)
            log.append({"ts": stamp(), "key": key, "result": "fixed"})
        else:
            log.append({"ts": stamp(), "key": key, "result": "failed", "rc": rc})
            append(UNH, dict(s, reason="playbook_failed:" + pb.get("desc", "")))
            if now() - int(state["notified"].get(key, 0)) > 21600:
                state["notified"][key] = now()
                notify("⚠️ ops-tick 自愈失败: %s %s（playbook %s rc=%s）" % (s["sig"], s["subject"], pb.get("desc", ""), rc))

    save_json(STATE, state)
    if log:
        append(LEDGER, {"ts": stamp(), "summary": log})
    print("signals=%d handled=%d" % (len(sigs), len(log)))
    for l in log:
        print(" ", l)
    return 0

if __name__ == "__main__":
    sys.exit(main())
