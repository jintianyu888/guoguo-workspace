#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proactive-scan.py — 主动巡检与自愈（2026-12-11 主公令：别等我发现）

每 30 分钟零 token 跑一次。做的事：
 1) 采集信号：失败/超时的定时任务、失败的用户服务、告警台账、规则违规、静音事件、磁盘水位、卡住检测
 2) 分级：L1 自愈（可逆、无风险，直接做并记账）｜L2 我处理（进队列）｜L3 报主公一次
 3) 只输出"新问题"，同类问题按 24h 去重，避免又变成刷屏
输出：state/work/proactive/latest.json + latest.md，有新 L2/L3 时发给 main（agent-msg）
"""
import json, os, re, subprocess, sys, time, hashlib

WS = os.path.expanduser("~/.openclaw/workspace")
OUT = os.path.join(WS, "state/work/proactive")
SEEN = os.path.join(OUT, "seen.json")
os.makedirs(OUT, exist_ok=True)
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
save(SEEN, seen)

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

# 有新 L2/L3 → 推 main 自己处理（不打扰主公）
l2 = [f for f in fresh if f["level"] in ("L2", "L3")]
if l2:
    body = "【主动巡检】%d 项新发现\n" % len(l2) + "\n".join("- [%s] %s｜%s" % (f["level"], f["title"], f["detail"][:120]) for f in l2[:8])
    with open("/tmp/proactive-msg.txt", "w") as f:
        f.write(body)
    run("cd %s && bash tools/agent-msg.sh send main --no-wake \"$(cat /tmp/proactive-msg.txt)\"" % WS, 60)

print(json.dumps({"healed": len(healed), "fresh": len(fresh), "l2": len(l2)}, ensure_ascii=False))
