#!/usr/bin/env bash
# app-alert.sh —— 某应用连续重启失败后告警一次（事件驱动，不轮询）
set -u
UNIT=${1:-unknown}
W=/home/j/.openclaw/workspace
LOG=$W/state/work/app-alert.log
TS=$(date '+%F %T')
ST=$(systemctl --user show "$UNIT" -p Result -p NRestarts -p ActiveState --value 2>/dev/null | tr '\n' ' ')
echo "$TS $UNIT $ST" >> "$LOG"
MSG="应用看护：$UNIT 连续重启 5 次仍失败，systemd 已停手。状态: $ST。处理: bash $W/tools/apps-health.sh 或 systemctl --user restart $UNIT"
if [ -x "$W/tools/notify.sh" ]; then timeout 20 "$W/tools/notify.sh" --alert "$MSG" >/dev/null 2>&1 || true; fi
exit 0
