#!/usr/bin/env bash
# ctx-auto-rotate.sh — 上下文超阈值自动轮换（2026-12-06）
set -uo pipefail
W=/home/j/.openclaw/workspace
THRESH=${CTX_THRESHOLD:-150000}
now=$(/home/j/.npm-global/bin/openclaw sessions --all-agents --json --limit all 2>/dev/null \
  | python3 -c 'import json,sys
d=json.load(sys.stdin)
b=0
for s in d.get("sessions",[]):
    if s.get("key","").startswith("agent:main:"):
        b=max(b,int(s.get("totalTokens") or 0))
print(b)' 2>/dev/null || echo 0)
now=${now:-0}
echo "[$(date "+%F %T")] main tokens=$now threshold=$THRESH"
if [ "$now" -ge "$THRESH" ] 2>/dev/null; then
  echo "触发自轮换"
  exec bash "$W/tools/self-rotate.sh"
fi
