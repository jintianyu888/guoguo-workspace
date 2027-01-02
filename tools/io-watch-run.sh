#!/bin/bash
# io-watch-run.sh —— systemd 单元包装（2026-11-02 迁移）
# 原 cron delivery.mode=none：io-watch.sh 只把告警 print 到 stdout，等于被丢弃。
# 迁移后补上真实投递（走 notify.sh --alert，失败回落网关 CLI 并记失败日志）。
# 脚本自身有状态去重（只在"出现/解除"时输出）。
set -u
W=/home/j/.openclaw/workspace
out=$(bash "$W/tools/io-watch.sh" 2>&1)
rc=$?
if [ -n "$out" ]; then
  ST="$W/state/.iowatch/last"
  CLASS="--alert"
  if [ -f "$ST" ] && [ ! -s "$ST" ] && [ $(( $(date +%s) - $(stat -c %Y "$ST" 2>/dev/null || echo 0) )) -le 300 ] && printf '%s' "$out" | grep -q '已解除' && ! printf '%s' "$out" | grep -qE '发现|异常'; then
    CLASS="--class report"
  fi
  if [ "$CLASS" = "--class report" ]; then
    NOTIFY_FROM=maint NOTIFY_BELONG=maint bash "$W/tools/notify.sh" $CLASS "$out" >/dev/null 2>&1 \
      || { echo "$(date '+%F %T') NOTIFY_FAIL $out" >> "$W/state/io-watch-notify-fail.log"; printf '%s\n' "$out"; }
  else
    bash "$W/tools/notify.sh" $CLASS "$out" >/dev/null 2>&1 \
      || { echo "$(date '+%F %T') NOTIFY_FAIL $out" >> "$W/state/io-watch-notify-fail.log"; printf '%s\n' "$out"; }
  fi
fi
exit $rc
