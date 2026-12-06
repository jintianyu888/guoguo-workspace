#!/usr/bin/env bash
# r-ctx-rotate.sh — R54 管家上下文轮换体系自检（零 token）
set -uo pipefail
W=/home/j/.openclaw/workspace
fail=0
for u in oc-ctx-rotate.timer oc-butler-rollover.timer; do
  systemctl --user is-enabled "$u" >/dev/null 2>&1 || { echo "未启用 $u"; fail=1; }
  systemctl --user is-active "$u" >/dev/null 2>&1 || { echo "未激活 $u"; fail=1; }
done
for f in tools/self-rotate.sh tools/ctx-auto-rotate.sh tools/nightly-rollover.sh tools/butler-rollover.py; do
  [ -f "$W/$f" ] || { echo "缺脚本 $f"; fail=1; }
done
last=$(grep "^# rollover" "$W/state/work/butler-rollover.log" 2>/dev/null | tail -1 | sed "s/^# rollover //;s/ dry.*//")
if [ -z "$last" ]; then echo "夜间轮换无记录"; fail=1; else
  ts=$(date -d "$last" +%s 2>/dev/null || echo 0); now=$(date +%s)
  [ "$ts" -gt 0 ] && [ $((now-ts)) -le 172800 ] || { echo "夜间轮换过旧：$last"; fail=1; }
fi
systemctl --user list-timers oc-ctx-rotate.timer --no-pager 2>/dev/null | grep -q "oc-ctx-rotate" || { echo "白天扫描无下次触发"; fail=1; }
[ "$fail" = 0 ] && echo "上下文轮换体系正常"
exit $fail
