#!/usr/bin/env bash
# scan-recheck.sh — 周五扫新 21:00 复查（R68）
# 用法: bash tools/scan-recheck.sh
set -uo pipefail
W=/home/j/.openclaw/workspace
cd "$W" || exit 1
out=$(python3 tools/scan-check.py --days 7 2>&1)
miss=$(printf '%s\n' "$out" | awk '/MISS|STALE/{print $1}')
summary=$(printf '%s\n' "$out" | tail -3 | tr '\n' ' ')
if [ -n "$miss" ]; then
  for id in $miss; do
    bash "$W/tools/agent-msg.sh" send "$id" "【扫新二次催办 · R68】21:00 复查你还没有 state/work/scan/$id.jsonl 记录（要看你自己工作区下的路径）。今天 21:30 前补一条可落地候选，写清 at/domain/candidate/source/why/test/verdict/action；仍缺就进周报点名。" >/dev/null 2>&1 || true
  done
  msg="📋 扫新复查 21:00｜待补 $(echo $miss | tr ' ' '、')｜已二次催办"
else
  msg="📋 扫新复查 21:00｜七家全部有记录 ✅"
fi
echo "$(date '+%F %T') $msg" >> "$W/state/work/scan-recheck.log"
bash "$W/tools/notify.sh" "$msg" >/dev/null 2>&1 || true
printf '%s\n' "$out" | tail -10
