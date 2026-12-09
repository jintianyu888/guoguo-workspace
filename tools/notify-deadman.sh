#!/bin/bash
# notify-deadman.sh v1 (2026-11-30) — 告警通道失效兜底：notify 推送失败必须被看见
# 背景：197 处调用点用 >/dev/null 2>&1 吞掉 notify 的 rc，通道一坏就整链静默
set -uo pipefail
W=/home/j/.openclaw/workspace
F=/home/j/.openclaw/state/notify-fail.log
OFF=$W/state/work/.notify-deadman-offset
LOG=$W/state/work/notify-deadman.log
WH=/home/j/.config/feishu-alert-webhook
mkdir -p "$(dirname "$F")" "$W/state/alerts"
touch "$F"
cur=$(stat -c%s "$F")
last=$(cat "$OFF" 2>/dev/null || echo 0)
if [ "$cur" -le "$last" ]; then exit 0; fi
new=$(tail -c +$((last+1)) "$F" | head -20)
cnt=$(printf "%s\n" "$new" | grep -c . || true)
echo "$cur" > "$OFF"
msg="【告警通道异常】notify 推送失败 ${cnt} 条（近 15 分钟）。最近一条：$(printf "%s" "$new" | tail -1 | cut -c1-120)"
echo "[$(date "+%F %T")] $msg" >> "$LOG"
echo "{\"ts\":\"$(date "+%F %T")\",\"count\":${cnt}}" >> "$W/state/alerts/deadman.jsonl"
if [ -s "$WH" ]; then
  url=$(head -n 1 "$WH" | tr -d "\r\n")
  msg=$(printf '%s' "$msg" | python3 /home/j/.openclaw/workspace/tools/notify-normalize.py "notify-deadman·自动" "维护管家(maint)" 2>/dev/null)
  payload=$(python3 -c "import json,sys;print(json.dumps({\"msg_type\":\"text\",\"content\":{\"text\":sys.argv[1]}}))" "$msg")
  if curl -s -m 10 -X POST -H "Content-Type: application/json" -d "$payload" "$url" >/dev/null 2>&1; then
    echo "  resent via webhook OK" >> "$LOG"
  else
    echo "  webhook resend FAILED" >> "$LOG"
  fi
fi
exit 0
