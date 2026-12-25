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
ROUTES = os.path.join(OPS, "routes.json")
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

TASKS_CLI = os.path.join(W, "tools/tasks-db.py")
TASKS_JSON = os.path.join(W, "state/tasks/tasks.json")

def next_task_no():
    try:
        subprocess.run(["python3", TASKS_CLI, "export"], capture_output=True, text=True, timeout=20)
        items = json.load(open(TASKS_JSON, encoding="utf-8")).get("items", [])
        return max([x.get("no", 0) for x in items] + [0]) + 1
    except Exception:
        return None

def create_task(s, route, ev):
    """按 routes.json 建任务（走官方 tasks-db.py，必须带 verify）。返回 no / 'dup' / None"""
    no = next_task_no()
    if not no:
        return None
    owner = route.get("owner") or "main"
    title = (route.get("title") or "ops 信号 {sig}：{subject}") + "｜" + str(s.get("subject"))
    title = title.format(sig=s.get("sig"), subject=s.get("subject"))[:160]
    verify = route.get("verify") or "python3 tools/ops-status.py"
    note = "来自 ops-tick 信号 %s|%s：%s" % (s.get("sig"), s.get("subject"), ev[:120])
    args = ["python3", TASKS_CLI, "add", str(no), title, "prio=%d" % int(route.get("prio", 2)),
            "group=" + owner, "verify=" + verify, "note=" + note]
    rc, out = sh(" ".join(shlex.quote(a) for a in args), timeout=60)
    if rc == 0:
        return no
    if rc == 6:
        return "dup"
    return None

def notify(msg):
    # 2026-12-24 修：json.dumps 会把中文/emoji 变成字面 \uXXXX 发出去（截图里 \u26a0\ufe0f ops-tick 乱码）；改 shlex.quote
    sh("bash %s/tools/notify.sh %s" % (W, shlex.quote(msg)), timeout=60)

def _load_active_migration(state):
    """旧版 signals.jsonl 只有 open → 迁移成 active 表，first_at 从现在算起（避免老信号瞬间刷屏）。"""
    if "active" in state:
        return state
    state["active"] = {}
    if not os.path.exists(SIG):
        return state
    last = {}
    for line in open(SIG, encoding="utf-8"):
        try:
            r = json.loads(line)
            last[r.get("sig") + "|" + r.get("subject")] = r
        except Exception:
            pass
    t = stamp()
    for key, r in last.items():
        if r.get("status") in ("open", "escalated", "l3"):
            state["active"][key] = {"sig": r.get("sig"), "subject": r.get("subject"),
                                    "first_at": now(), "first_at_str": t, "status": "open",
                                    "attempts": 0, "evidence": (r.get("evidence") or "")[:180],
                                    "migrated_from": r.get("at")}
    return state


def main():
    os.makedirs(OPS, exist_ok=True)
    lf = open(LOCK, "w")
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        print("another ops-tick running"); return 0

    pbs = load_json(PB, {})
    routes = load_json(ROUTES, {})
    created_count = [0]
    state = load_json(STATE, {"seen": {}, "notified": {}})
    state = _load_active_migration(state)
    state.setdefault("active", {})
    sigs = detect()
    active = {s["sig"] + "|" + s["subject"]: s for s in sigs}
    log = []

    if DRY:
        print("DRY signals=%d tracked=%d" % (len(sigs), len(state["active"])))
        for s in sigs:
            print(" ", s["sig"], s["subject"], pbs.get(s["sig"], {}).get("desc", "NO_PLAYBOOK"))
        return 0

    # 1) 信号已消失 → fixed
    for key in list(state["active"].keys()):
        if key in active:
            continue
        rec = state["active"].pop(key)
        dur = now() - int(rec.get("first_at", now()))
        append(SIG, {"sig": rec.get("sig"), "subject": rec.get("subject"), "status": "fixed",
                     "at": stamp(), "first_at": rec.get("first_at_str"), "duration_s": dur,
                     "evidence": (rec.get("evidence") or "")[:180]})
        append(LEDGER, {"ts": stamp(), "key": key, "result": "closed", "duration_s": dur})
        state["notified"].pop(key, None)
        log.append({"ts": stamp(), "key": key, "result": "closed"})

    # 2) 活跃信号：状态机 open → escalated(30m) → l3(24h) → fixed
    for key, s in active.items():
        rec = state["active"].get(key)
        if rec is None:
            rec = {"sig": s["sig"], "subject": s["subject"], "first_at": now(),
                   "first_at_str": stamp(), "status": "open", "attempts": 0,
                   "evidence": (s.get("evidence") or "")[:180]}
            state["active"][key] = rec
            append(SIG, dict(s, status="open", at=stamp(), first_at=rec["first_at_str"]))
        age = now() - int(rec["first_at"])
        if rec["status"] == "open" and age >= 1800:
            route = routes.get(s["sig"]) or {"owner": "main", "prio": 2}
            tno = None
            if created_count[0] < 3:
                res = create_task(s, route, s.get("evidence") or "")
                if res == "dup":
                    rec["task_dup"] = True
                elif res:
                    tno = res
                    created_count[0] += 1
            if tno:
                rec["status"] = "tasked"
                rec["task_no"] = tno
                rec["escalated_at"] = stamp()
                append(SIG, {"sig": s["sig"], "subject": s["subject"], "status": "tasked",
                             "at": stamp(), "first_at": rec["first_at_str"], "age_s": age,
                             "task_no": tno, "owner": route.get("owner", "main"),
                             "evidence": (s.get("evidence") or "")[:180]})
                notify("🧾 ops-tick 派单 #%s: %s %s → %s（30分钟未闭环）" % (
                    tno, s["sig"], s["subject"], route.get("owner", "main")))
                log.append({"ts": stamp(), "key": key, "result": "tasked", "task_no": tno})
            else:
                rec["status"] = "escalated"
                rec["escalated_at"] = stamp()
                append(SIG, {"sig": s["sig"], "subject": s["subject"], "status": "escalated",
                             "at": stamp(), "first_at": rec["first_at_str"], "age_s": age,
                             "evidence": (s.get("evidence") or "")[:180]})
                notify("⚠️ ops-tick 30分钟未闭环: %s %s | %s" % (s["sig"], s["subject"], (s.get("evidence") or "")[:120]))
                log.append({"ts": stamp(), "key": key, "result": "escalated"})
        elif rec["status"] in ("escalated", "tasked") and age >= 86400 and not rec.get("l3"):
            rec["l3"] = stamp()
            append(SIG, {"sig": s["sig"], "subject": s["subject"], "status": "l3",
                         "at": stamp(), "first_at": rec["first_at_str"], "age_s": age,
                         "evidence": (s.get("evidence") or "")[:180]})
            notify("🔴 ops-tick 24小时未闭环: %s %s | %s" % (s["sig"], s["subject"], (s.get("evidence") or "")[:120]))
            log.append({"ts": stamp(), "key": key, "result": "l3"})

        # 30 分钟内不重复跑 playbook
        if now() - int(state["seen"].get(key, 0)) < 1800:
            continue
        state["seen"][key] = now()
        rec["attempts"] = int(rec.get("attempts", 0)) + 1
        pb = pbs.get(s["sig"])
        if not pb:
            if rec["attempts"] == 1:
                append(UNH, dict(s, reason="no_playbook"))
            if now() - int(state["notified"].get(key, 0)) > 21600:
                state["notified"][key] = now()
                notify("⚠️ ops-tick 未处理信号: %s %s | %s" % (s["sig"], s["subject"], (s.get("evidence") or "")[:120]))
            log.append({"ts": stamp(), "key": key, "result": "no_playbook"})
            continue
        action = pb.get("action", "")
        cmd = action.replace("{subject}", s["subject"]).replace("{mount}", s["subject"])
        rc, out = sh(cmd, timeout=int(pb.get("timeout", 600)))
        time.sleep(1)
        still = [x for x in detect() if x["sig"] == s["sig"] and x["subject"] == s["subject"]]
        ok = (len(still) == 0) and (rc == 0 or pb.get("accept_rc"))
        append(LEDGER, {"ts": stamp(), "key": key, "playbook": pb.get("desc", ""),
                        "cmd": cmd, "rc": rc, "fixed": bool(ok), "out": out[-300:]})
        if ok:
            append(SIG, {"sig": s["sig"], "subject": s["subject"], "status": "fixed",
                         "at": stamp(), "first_at": rec["first_at_str"],
                         "duration_s": now() - int(rec["first_at"]),
                         "evidence": "playbook:" + pb.get("desc", "")})
            state["active"].pop(key, None)
            state["seen"].pop(key, None)
            state["notified"].pop(key, None)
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
