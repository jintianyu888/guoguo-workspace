#!/usr/bin/env bash
# nightly-rollover.sh — 夜间全管家轮换 + 一条汇总（2026-12-06 主公令）
set -uo pipefail
W=/home/j/.openclaw/workspace
LOG=$W/state/work/butler-rollover.log
before=0; [ -f "$LOG" ] && before=$(wc -l < "$LOG")
python3 "$W/tools/butler-rollover.py" --run
rc=$?
new=$(tail -n +$((before+1)) "$LOG" 2>/dev/null)
ok=$(printf '%s\n' "$new" | grep -c ' OK 动作')
fail=$(printf '%s\n' "$new" | grep -c ' FAIL 动作')
skip=$(printf '%s\n' "$new" | grep -c ' SKIP 活跃')
MSG="【夜间轮换】$(date '+%m-%d %H:%M') 全管家过一遍：已重置接续 $ok 个，活跃跳过 $skip 个（白天按阈值再自轮换），失败 $fail 个。摘要都在 state/rollover/。"
echo "$MSG"
timeout 60 bash "$W/tools/notify.sh" "$MSG" >/dev/null 2>&1 || true
# 果果主会话：夜间只在真超阈值(10万)时自轮换，避免每天打断接续（2026-12-06）
bash "$W/tools/ctx-auto-rotate.sh" --agent main --threshold 100000 2>&1 | tail -3
exit $rc
