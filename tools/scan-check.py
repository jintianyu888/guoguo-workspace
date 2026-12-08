#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan-check.py — 主动进取稽核（R68）
每个管家 7 天内必须有 >=1 条 state/work/scan/<id>.jsonl 记录（字段齐全）。
用法: python3 tools/scan-check.py [--quiet] [--days 7]
"""
import json, os, sys, time, glob

WS = "/home/j/.openclaw/workspace"
CFG = "/home/j/.openclaw/openclaw.json"
REQUIRED = ["main", "model", "backup", "maint", "work", "sheet-music", "print"]
GRACE_UNTIL = "2026-12-15"
FIELDS = ["at", "domain", "candidate", "source", "verdict"]

def arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default

days = int(arg("--days", "7"))
quiet = "--quiet" in sys.argv
now = time.time()
in_grace = time.strftime("%F") <= GRACE_UNTIL

try:
    cfg = json.load(open(CFG, encoding="utf-8"))
    ents = (cfg.get("agents") or {}).get("entries", {})
except Exception:
    ents = {}

rows, bad = [], 0
for aid in REQUIRED:
    wsp = ((ents.get(aid) or {}).get("workspace") or "").rstrip("/")
    if not wsp or not os.path.isdir(wsp):
        rows.append((aid, "n/a", "无工作区"))
        continue
    f = os.path.join(wsp, "state/work/scan/%s.jsonl" % aid)
    if not os.path.exists(f):
        rows.append((aid, "MISS", "缺记录文件"))
        bad += 1
        continue
    newest, n, incomplete = 0, 0, 0
    for line in open(f, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        n += 1
        if not all(r.get(k) for k in FIELDS):
            incomplete += 1
        ts = r.get("at", "")
        try:
            t = time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) if "T" in ts else time.mktime(time.strptime(ts[:19], "%Y-%m-%d %H:%M:%S"))
        except Exception:
            t = 0
        newest = max(newest, t)
    age = (now - newest) / 86400 if newest else 999
    if age <= days and n > 0:
        rows.append((aid, "OK", "%d 条 / 最新 %.1f 天前" % (n, age)))
    else:
        rows.append((aid, "STALE", "%d 条 / 最新 %s" % (n, ("%.1f 天前" % age) if newest else "无有效时间")))
        bad += 1

if not quiet:
    print("扫新稽核（R68）｜窗口 %d 天｜宽限至 %s%s" % (days, GRACE_UNTIL, "（宽限期内，缺记录只告警）" if in_grace else ""))
    for aid, st, info in rows:
        print("  %-10s %-6s %s" % (aid, st, info))
    print("结论：%d 项待补" % bad)

sys.exit(0 if (bad == 0 or in_grace) else 1)
