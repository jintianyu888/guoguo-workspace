#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cron-effective-check.py — 回归检查（R88）：审计脚本不得再裸读 cron list，白天不得开静默窗。"""
import os, sys
W = "/home/j/.openclaw/workspace"
MUST = [
    "tools/daily-gate.py", "tools/schedule-audit.py", "tools/schedule-plan.py",
    "tools/automation-audit.sh", "tools/butler-fact-pack.sh", "tools/maintenance/maint-status.sh",
    "tools/full-selfcheck.sh", "tools/stability-check.sh", "tools/upgrade-acceptance.sh",
    "tools/post-upgrade-check.sh", "tools/cap_lib.py", "tools/cron-failure-alert.py",
    "tools/inspector.py", "/home/j/openclaw-workspaces/maint/tools/maint-cron-view.sh",
]
bad = []
hp = os.path.join(W, "tools/cron-list-effective.py")
if not os.path.exists(hp):
    bad.append("缺少 tools/cron-list-effective.py")
for f in MUST:
    p = f if f.startswith("/") else os.path.join(W, f)
    if not os.path.exists(p):
        bad.append("缺文件 " + f); continue
    txt = open(p, encoding="utf-8", errors="ignore").read()
    if "cron-list-effective.py" not in txt:
        bad.append("未走统一取数 " + f)
# 静默入口：三处必须带白天闸门
for f, marker in [("tools/backup-run.sh", "不在备份窗口"), ("tools/backup-with-quiet.sh", "不在备份窗口"), ("tools/backup-quiet.py", "不在备份窗口")]:
    p = os.path.join(W, f)
    if not os.path.exists(p):
        bad.append("缺文件 " + f); continue
    if marker not in open(p, encoding="utf-8", errors="ignore").read():
        bad.append("缺白天时间闸门 " + f)
# R04 修复指引不得再鼓励白天直接跑 backup-run
rp = os.path.join(W, "tools/rules.json")
try:
    import json
    rules = json.load(open(rp, encoding="utf-8")).get("rules", [])
    r04 = next((x for x in rules if x.get("id") == "R04"), {})
    if "不要在白天直接跑 backup-run" not in (r04.get("fix") or ""):
        bad.append("R04 fix 仍可能让日审白天跑备份")
except Exception as e:
    bad.append("rules.json 读取失败: " + repr(e))
if bad:
    print("CRON_EFFECTIVE_CHECK_FAIL")
    for x in bad: print(" -", x)
    sys.exit(1)
print("CRON_EFFECTIVE_CHECK_OK")
sys.exit(0)
