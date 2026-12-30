#!/usr/bin/env bash
# backup-with-quiet.sh —— 备份前暂停非紧急任务，结束后无条件恢复
set -uo pipefail
WS=/home/j/.openclaw/workspace
MARK="$WS/state/work/.backup-quiet"
QLOG="$WS/state/work/backup-quiet.log"
if [ $# -lt 1 ]; then echo "用法: $0 <命令...>"; exit 2; fi
# 2026-12-30：静默入口也加时间闸门，避免绕过 backup-run 在白天暂停全局任务。
if [ "${BACKUP_QUIET_FORCE:-}" != "1" ]; then
  _h=$(TZ=Asia/Shanghai date +%H)
  case "$_h" in
    00|01|02|03|04|05|06|07) ;;
    *) echo "[quiet] 拒绝：不在备份窗口 00:00-08:00（hour=$_h），不暂停任何任务"; exit 7;;
  esac
else
  printf '[%s] FORCE backup-with-quiet user=%s\n' "$(date '+%F %T')" "$(id -un 2>/dev/null || echo ?)" >> "$WS/state/work/backup-force.log"
fi
python3 "$WS/tools/backup-quiet.py" pause || {
  echo "[quiet] 暂停失败，继续备份"
  bash "$WS/tools/notify.sh" "⚠️ 备份静默 pause 失败，本次备份将在无静默下运行（IO 可能紧张），请检查 openclaw cron 命令是否正常" || true
}
printf '%s %s\n' "$(date '+%F %T')" "${BACKUP_QUIET_FORCE:+FORCE}" > "$MARK"
printf '[%s] PAUSE start force=%s\n' "$(date '+%F %T')" "${BACKUP_QUIET_FORCE:-0}" >> "$QLOG"
cleanup_q(){ python3 "$WS/tools/backup-quiet.py" resume || true; printf '[%s] RESUME done\n' "$(date '+%F %T')" >> "$QLOG"; rm -f "$MARK"; }
trap cleanup_q EXIT INT TERM
"$@"
rc=$?
echo "[quiet] 备份退出码=$rc"
exit $rc
