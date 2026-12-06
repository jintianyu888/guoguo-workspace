#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cap-consistency.py — 能力台账口径自检（R57）
把 state/capability/latest.json 里的工具数/cron 数与现场实算比对，不一致就红。
"""
import json, sys
sys.path.insert(0, "/home/j/.openclaw/workspace/tools")
import cap_lib

S = "/home/j/.openclaw/workspace/state/capability/latest.json"
snap = json.load(open(S))
ws = cap_lib.agent_workspaces()
cron = cap_lib.cron_counts()
bad = []
for aid, a in snap["agents"].items():
    t = cap_lib.count_tools(ws.get(aid, ""))
    c = cron.get(aid, 0)
    o = a.get("obj") or {}
    if o.get("tools") != t or o.get("cron") != c:
        bad.append("%s 台账 tools=%s cron=%s / 实算 tools=%s cron=%s" % (aid, o.get("tools"), o.get("cron"), t, c))
if bad:
    print("口径不一致 %d 项：" % len(bad))
    for b in bad[:10]:
        print("  " + b)
    sys.exit(1)
print("能力台账口径一致（%d 个管家）" % len(snap["agents"]))
