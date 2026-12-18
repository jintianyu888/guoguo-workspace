#!/usr/bin/env python3
# cron-cap-check.py — 2026-12-18 主公令: 定时任务总数 <= 100（超了先合并/删/日化）
# 返回 0 合规 / 1 超限 / 2 读取失败
import json, subprocess, sys

CLI = "/home/j/.npm-global/bin/openclaw"
try:
    out = subprocess.run([CLI, "cron", "list", "--json"], capture_output=True, text=True, timeout=90).stdout
    d = json.loads(out)
except Exception as e:
    print("cron-cap-check: 读取失败: %s" % e)
    sys.exit(2)
js = d if isinstance(d, list) else (d.get("jobs") or d.get("automations") or [])
n = len(js)
en = sum(1 for j in js if j.get("enabled"))
print("cron 总数 %d 启用 %d 上限 100" % (n, en))
sys.exit(0 if n <= 100 else 1)
