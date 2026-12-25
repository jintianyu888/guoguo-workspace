#!/usr/bin/env python3
"""ops-status.py —— 信号总线状态简报（日审检查项 · 零 token）
读 state/ops/signals.jsonl（每 key 最后状态）+ unhandled.jsonl。
rc=1 表示有 30 分钟未闭环（escalated）或 24 小时未闭环（l3）。
"""
import json, os, time, datetime

W = "/home/j/.openclaw/workspace"
SIG = os.path.join(W, "state/ops/signals.jsonl")
UNH = os.path.join(W, "state/ops/unhandled.jsonl")

def parse(t):
    try:
        return time.mktime(time.strptime(t, "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return 0

last = {}
fixed24 = []
if os.path.exists(SIG):
    for line in open(SIG, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        k = str(r.get("sig")) + "|" + str(r.get("subject"))
        last[k] = r
        if r.get("status") == "fixed" and time.time() - parse(r.get("at", "")) < 86400:
            fixed24.append(r)

open_n = esc = tasked = l3 = 0
oldest = None
for k, r in last.items():
    st = r.get("status")
    if st in ("open", "escalated", "tasked", "l3"):
        open_n += 1
        if st == "escalated": esc += 1
        if st == "tasked": tasked += 1
        if st == "l3": l3 += 1
        fa = parse(r.get("first_at") or r.get("at", ""))
        if fa and (oldest is None or fa < oldest): oldest = fa

unh24 = 0
if os.path.exists(UNH):
    for line in open(UNH, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if time.time() - parse(r.get("at", "")) < 86400:
            unh24 += 1

durs = [int(r.get("duration_s", 0)) for r in fixed24]
avg_min = round(sum(durs) / len(durs) / 60, 1) if durs else 0
old_hm = ""
if oldest:
    mins = int((time.time() - oldest) / 60)
    old_hm = "%dh%02dm" % (mins // 60, mins % 60)
bad = esc + l3 > 0
flag = "⚠️" if bad else "✅"
print("%s ops 信号：在跟 %d（已派单 %d）｜30分钟未闭环 %d｜24小时未闭环 %d｜最老 %s｜近24h关单 %d（平均 %.1f 分钟）｜近24h未处理记录 %d" % (
    flag, open_n, tasked, esc, l3, old_hm or "-", len(fixed24), avg_min, unh24))
for k, r in last.items():
    if r.get("status") in ("escalated", "l3"):
        print("  · %s｜%s｜%s" % (r.get("status"), k, (r.get("evidence") or "")[:90]))
raise SystemExit(1 if bad else 0)
