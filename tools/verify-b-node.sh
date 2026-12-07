#!/bin/bash
# verify-b-node.sh — 验证 B 机 node 已升级并在线（任务 #0 验收）
set -euo pipefail
cd /home/j/.openclaw/workspace
openclaw nodes list --json | python3 -c '
import json,sys,time
d=json.load(sys.stdin)
n=[x for x in d.get("paired",[]) if x.get("displayName")=="MyPC-Node"][0]
v=tuple(int(x) for x in n["version"].split("."))
assert v >= (2026,12,3), "B version too old: "+n["version"]
age=(time.time()*1000-n.get("lastSeenAtMs",0))/1000
assert age < 600, "B not seen for %.0fs" % age
print("B_OK version=%s lastSeen=%.0fs" % (n["version"], age))
'
