#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proactive-scan.py — 主动巡检与自愈（2026-12-11 主公令：别等我发现）

每 30 分钟零 token 跑一次。做的事：
 1) 采集信号：失败/超时的定时任务、失败的用户服务、告警台账、规则违规、静音事件、磁盘水位、卡住检测
 2) 分级：L1 自愈（可逆、无风险，直接做并记账）｜L2 我处理（进队列）｜L3 报主公一次
 3) 只输出"新问题"，同类问题按 24h 去重，避免又变成刷屏
输出：state/work/proactive/latest.json + latest.md，有新 L2/L3 时发给 main（agent-msg）
"""
import json, os, re, subprocess, sys, time, hashlib, fcntl

WS = os.path.expanduser("~/.openclaw/workspace")
OUT = os.path.join(WS, "state/work/proactive")
SEEN = os.path.join(OUT, "seen.json")
TASKMAP_NOTE = "主动巡检待办（自动建单）"
os.makedirs(OUT, exist_ok=True)
# 防并发重入（同一时刻只允许一个 scan 落账）
_lockf = open(os.path.join(OUT, ".lock"), "w")
try:
    fcntl.flock(_lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print(json.dumps({"skipped": "lock busy"}, ensure_ascii=False)); sys.exit(0)
NOW = time.time()
DAY = time.strftime("%Y-%m-%d")

def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return 99, "", str(e)

def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default

def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

findings = []   # (level, key, title, detail, action)
# 只自动重启这几个「短任务/守护」单元；其余失败一律只报不碰（长任务重启可能打断正在跑的活）
AUTOHEAL_UNITS = {
    "maker-print-watch.service",
    "oc-jikuang.service",
    "oc-jikuang-a.service",
    "oc-gateway-watchdog.service",
}

# ---------- 1. 失败的定时任务 ----------
rc, out, _ = run("cd %s && python3 tools/job-ledger.py report 24 2>/dev/null" % WS, 60)
if rc == 0 and out:
    for line in out.splitlines():
        if line.startswith("近 24 小时"):
            continue  # 跳过汇总头，避免汇总行进 fresh 反复建单
        if re.search(r"(fail|error|timeout|超时|失败)", line, re.I):
            key = "job:" + hashlib.sha1(line.encode()).hexdigest()[:10]
            findings.append(("L2", key, "定时任务失败/超时", line.strip()[:300], "查 jobs.db 定位任务并重试或改期"))

# ---------- 2. 失败的用户服务（L1 可自愈） ----------
rc, out, _ = run("systemctl --user list-units --state=failed --no-legend --plain 2>/dev/null", 30)
healed = []
if rc == 0:
    for line in out.splitlines():
        parts = line.split()
        if parts:
            unit = parts[0]
            if unit in AUTOHEAL_UNITS:
                r1, _, _ = run("systemctl --user reset-failed %s" % unit, 20)
                r2, _, _ = run("systemctl --user restart %s" % unit, 40)
                healed.append({"unit": unit, "rc_reset": r1, "rc_restart": r2})
                if r2 == 0:
                    findings.append(("L1-done", "svc:" + unit, "服务失败已自动重启", unit, "已 restart，观察 10 分钟"))
                else:
                    findings.append(("L2", "svcfail:" + unit + ":" + DAY, "服务重启失败", "%s rc=%s" % (unit, r2), "看 journalctl --user -u %s" % unit))
            else:
                findings.append(("L2", "svc:" + unit, "服务失败（非白名单）", unit, "人工确认后再动"))

# ---------- 3. 告警台账：反复故障 ----------
alerts = load(os.path.join(WS, "state/work/alert-fix-ledger.jsonl"), []) if os.path.exists(os.path.join(WS, "state/work/alert-fix-ledger.jsonl")) else []
sig_count = {}
try:
    with open(os.path.join(WS, "state/work/alert-fix-ledger.jsonl")) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            sig = r.get("signature") or r.get("title") or ""
            if sig:
                sig_count[sig] = sig_count.get(sig, 0) + 1
except Exception:
    pass
for sig, n in sig_count.items():
    if n >= 2:
        findings.append(("L2", "recur:" + hashlib.sha1(sig.encode()).hexdigest()[:10],
                         "反复故障 %d 次" % n, sig[:200], "按 P2 规则出「止血 vs 根治」"))

# ---------- 4. 规则违规 ----------
viol = os.path.join(WS, "state/work/rule-violations.jsonl")
if os.path.exists(viol):
    n = 0
    today = 0
    with open(viol) as f:
        for line in f:
            n += 1
            if DAY in line:
                today += 1
    if today >= 3:
        findings.append(("L2", "viol:%s" % DAY, "今日规则违规 %d 条" % today, "state/work/rule-violations.jsonl", "逐条修或改规则"))

# ---------- 5. 静音/刷屏事件 ----------
bursts = os.path.join(WS, "state/notify/bursts.jsonl")
if os.path.exists(bursts):
    recent = []
    with open(bursts) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if time.time() - time.mktime(time.strptime(r["at"][:19], "%Y-%m-%dT%H:%M:%S")) < 86400:
                recent.append(r)
    for r in recent:
        findings.append(("L2", "burst:%s:%s" % (r.get("agent"), r.get("at","")[:13]),
                         "管家刷屏被静音：%s" % r.get("agent"), r.get("reason","") + " ｜ " + r.get("sample","")[:150],
                         "查该管家根因，别只靠静音"))

# ---------- 6. 磁盘水位 ----------
rc, out, _ = run("cd %s && python3 tools/space-audit.py --json 2>/dev/null | head -c 20000" % WS, 60)
if rc == 0 and out.startswith("{"):
    try:
        d = json.loads(out)
        for disk in d.get("disks", []):
            used = disk.get("used_pct") or 0
            if used >= 90:
                findings.append(("L2", "disk:" + disk.get("mount",""), "磁盘水位 %.0f%%" % used,
                                 "%s 剩 %s" % (disk.get("mount"), disk.get("free_h","?")), "按体积体检规则清理"))
    except Exception:
        pass

# ---------- 7. 卡住检测 ----------
rc, out, _ = run("cd %s && python3 tools/stuck-watch.py --quiet 2>/dev/null | head -30" % WS, 60)
if rc not in (0, 99) and out:
    findings.append(("L2", "stuck:" + DAY, "有任务卡住", out[:300], "按不卡住机制处理"))

# ---------- 4b. 规矩稽核红项 ----------
rl = load(os.path.join(WS, "state/work/rules-latest.json"), {})
bad_rows = [x for x in (rl.get("rows") or []) if not x.get("ok")]
if bad_rows:
    ids = ",".join(x.get("id", "?") for x in bad_rows)
    findings.append(("L2", "rules:" + ids[:80], "规矩稽核违规 %d 条" % len(bad_rows),
                     ids[:200], "逐条按 rules.json 修法清零"))

# ---------- 4c. 建议台账 P0 未处置 ----------
p0_ids = []
try:
    with open(os.path.join(WS, "state/approvals/proposals.jsonl")) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("status") == "new" and r.get("lvl") == "P0":
                p0_ids.append(r.get("id", "?"))
except Exception:
    pass
if p0_ids:
    findings.append(("L2", "props:p0", "建议台账 P0 未处置 %d 条" % len(p0_ids),
                     ",".join(p0_ids[:20]), "转任务逐条处理并更新台账"))

# ---------- 去重 ----------
seen = load(SEEN, {})
fresh = []
for lvl, key, title, detail, action in findings:
    last = seen.get(key, 0)
    if NOW - last < 86400 and lvl != "L1-done":
        continue
    seen[key] = NOW
    fresh.append({"level": lvl, "key": key, "title": title, "detail": detail, "action": action})
seen = {k: v for k, v in seen.items() if NOW - v < 7 * 86400}

res = {"at": time.strftime("%FT%T"), "day": DAY, "healed": healed, "fresh": fresh}
save(os.path.join(OUT, "latest.json"), res)

lines = ["# 主动巡检 %s" % res["at"], ""]
if healed:
    lines.append("## 已自愈")
    for h in healed:
        lines.append("- %s（reset=%s restart=%s）" % (h["unit"], h["rc_reset"], h["rc_restart"]))
if fresh:
    lines.append("")
    lines.append("## 新发现")
    for f in fresh:
        lines.append("- [%s] %s｜%s｜建议：%s" % (f["level"], f["title"], f["detail"], f["action"]))
if not healed and not fresh:
    lines.append("无新问题。")
open(os.path.join(OUT, "latest.md"), "w").write("\n".join(lines) + "\n")

# 把新的 L2/L3 落成任务账本里的待办，让自派工真的能接手（2026-12-17 修）
l2 = [f for f in fresh if f["level"] in ("L2", "L3")]
task_no = None
if l2:
    try:
        def _run(args, timeout=30):
            return subprocess.run(args, cwd=WS, capture_output=True, text=True, timeout=timeout)
        p = _run(["python3", "tools/tasks-db.py", "list", "--all"])
        rows = []
        for line in (p.stdout or "").splitlines():
            m = re.match(r"^#(\d+)\s+\[([^\]]+)\]\s+\S+\s+(.*)$", line)
            if m:
                rows.append((int(m.group(1)), m.group(2).strip(), m.group(3)))
        open_nos = [n for n, st, _ in rows if st in ("pending", "open", "in_progress")]
        existing = next((n for n, st, title in rows if st in ("pending", "open", "in_progress") and title.startswith(TASKMAP_NOTE)), None)
        if existing:
            task_no = existing
            # 去重：同 key 已在单里就不重复改 note（seen 24h 兜底 + 这里防刷）
            cur = _run(["python3", "tools/tasks-db.py", "show", str(existing)])
            cur_out = cur.stdout or ""
            if not cur_out:
                print("warn: tasks-db show empty for #%s" % existing)
            cur_note = ""
            for _ln in cur_out.splitlines():
                if _ln.startswith("notes"):
                    parts = _ln.split(None, 1)
                    cur_note = parts[1].strip() if len(parts) > 1 else ""
                    break
            fresh_keys = [f["key"] for f in l2 if (f["key"] + ":") not in cur_note]
            if fresh_keys:
                byk = {f["key"]: f["title"] for f in l2}
                add_brief = " | ".join("%s:%s" % (k, byk[k]) for k in fresh_keys)
                merged = (cur_note + " | " + add_brief) if cur_note else ("主动巡检查到：" + add_brief)
                r2 = _run(["python3", "tools/tasks-db.py", "set", str(existing), "note=" + merged])
                if r2.returncode != 0:
                    print("warn: set note failed rc=%s %s" % (r2.returncode, (r2.stderr or "")[:120]))
        elif len(open_nos) < 6:
            no = (max(n for n, _, _ in rows) + 1) if rows else 1
            brief = " | ".join("%s:%s" % (f["key"], f["title"]) for f in l2[:6])
            verify = "复跑 tools/proactive-scan.py 与 tools/rules-check.py，无对应 key"
            p = _run(["python3", "tools/tasks-db.py", "add", str(no), TASKMAP_NOTE,
                      "status=pending", "kind=fix", "grp=main", "prio=2",
                      "verify=" + verify, "note=" + brief[:300]], timeout=40)
            if p.returncode == 0:
                task_no = no
                _run(["python3", "tools/tasks-db.py", "set", str(no),
                      "due_plan=" + time.strftime("%Y-%m-%d %H:%M"), "eta_min=30"])
    except Exception as e:
        print("task create failed:", str(e)[:120])
if l2 and task_no is None:
    for f in l2:
        seen.pop(f["key"], None)
save(SEEN, seen)

# 有新 L2/L3 → 推 main 自己处理（不打扰主公）
if l2:
    body = "【主动巡检】%d 项新发现\n" % len(l2) + "\n".join("- [%s] %s｜%s" % (f["level"], f["title"], f["detail"][:120]) for f in l2[:8])
    with open("/tmp/proactive-msg.txt", "w") as f:
        f.write(body)
    run("cd %s && bash tools/agent-msg.sh send main --no-wake \"$(cat /tmp/proactive-msg.txt)\"" % WS, 60)

print(json.dumps({"healed": len(healed), "fresh": len(fresh), "l2": len(l2), "task": task_no}, ensure_ascii=False))
