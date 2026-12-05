#!/usr/bin/env bash
# node-version-drift.sh — 检查 B 机 OpenClaw 版本是否落后 A（零 token）
# 用法: --check（只查并落盘）| --json
set -uo pipefail
W=/home/j/.openclaw/workspace
OUT="$W/state/work/node-version.json"
RAW=$(timeout 240 bash "$W/tools/node-sync-b.sh" --check 2>&1)
A_VER=$(printf '%s\n' "$RAW" | grep -oE 'A 版本: [0-9.]+' | awk '{print $3}' | head -1)
B_VER=$(printf '%s\n' "$RAW" | grep -oE 'B_VER [0-9.]+' | awk '{print $2}' | head -1)
[ -z "$B_VER" ] && B_VER="unknown"
STATUS=ok
[ "$B_VER" = "unknown" ] && STATUS=unknown
[ "$B_VER" != "unknown" ] && [ "$A_VER" != "$B_VER" ] && STATUS=drift
mkdir -p "$(dirname "$OUT")"
python3 - "$OUT" "$A_VER" "$B_VER" "$STATUS" <<'PY'
import json,sys,time
p,a,b,s = sys.argv[1:5]
json.dump({"ts":time.strftime("%F %T"),"a":a,"b":b,"status":s},open(p,"w"),ensure_ascii=False,indent=1)
PY
if [ "${1:-}" = "--json" ]; then cat "$OUT"; else
  echo "A=$A_VER B=$B_VER status=$STATUS"
fi
[ "$STATUS" = drift ] && exit 1
exit 0
