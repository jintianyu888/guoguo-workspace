#!/usr/bin/env bash
# R30：余额快照不得超过 45 分钟（model-status.py 由哨兵 15 分钟刷新）
set -u
python3 - <<'PY'
import json, os, sys, datetime
p="/home/j/.openclaw/workspace/state/model-econ/balances.json"
if not os.path.exists(p):
    print("FAIL 缺 balances.json"); sys.exit(1)
d=json.load(open(p)); ts=d.get("updated_at")
if not isinstance(ts, str) or not ts.strip():
    print("FAIL updated_at 缺失"); sys.exit(1)
ts = ts.strip()
t = None
for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
    try:
        t = datetime.datetime.strptime(ts[:19] if "%S" in fmt else ts, fmt); break
    except Exception:
        continue
if t is None:
    try:
        t = datetime.datetime.fromisoformat(ts)
    except Exception:
        t = None
if t is None:
    print("FAIL updated_at 无法解析:", ts); sys.exit(1)
if t.tzinfo is not None:
    t = t.astimezone().replace(tzinfo=None)
age=(datetime.datetime.now()-t).total_seconds()/60
if age>45:
    print("FAIL 余额快照 %.0f 分钟未刷新（>45）→ systemctl --user start oc-model-sentinel.service" % age); sys.exit(1)
print("PASS R30 余额快照新鲜（%.0f 分钟前）" % age)
PY