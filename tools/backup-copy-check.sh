#!/bin/bash
# backup-copy-check.sh
# 目的：根治 WSL drvfs 9p 大文件读挂死（30 天 4 次）。复制层全部移到 Windows 侧 robocopy，
#       本脚本只做一件事：确认 Windows 复制任务确实覆盖了最新归档并每个目标都 ok。
# 依赖：X:\openclaw-tools\backup-copy.ps1；计划任务 OpenClaw-Backup-Copy(每日06:40)、-Verify(周日07:40 -Hash)
# 判据：copy-status.json 的 file 必须等于最新归档名，且 dests 全部 ok；否则触发一次任务，5 分钟后再判，仍不行就告警。
# 运行时：oc-backup-copy-check.timer 每日 07:10 + 09:30（0 token）
set -uo pipefail
export PATH=/home/j/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
STATUS=/mnt/x/openclaw-tools/copy-status.json
LOG=$W/state/work/backup-copy-check.log
PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
notify(){ timeout 60 bash "$W/tools/notify.sh" "$1" >/dev/null 2>&1 || true; }

NEWEST=$(ls -t /mnt/x/openclaw-backups/*.tar.gz 2>/dev/null | head -1)
[ -n "$NEWEST" ] || { say "no archive"; exit 0; }
BASE=$(basename "$NEWEST")

judge(){
  python3 - "$STATUS" "$BASE" <<'PY'
import json,sys
p,b=sys.argv[1],sys.argv[2]
try: d=json.load(open(p,encoding='utf-8-sig'))
except Exception: print('NO_STATUS'); raise SystemExit
if d.get('file')!=b: print('STALE'); raise SystemExit
bad=[k for k,v in (d.get('dests') or {}).items() if not (v or {}).get('ok')]
print('BAD:'+','.join(bad) if bad else 'OK')
PY
}

R=$(judge); say "check $BASE -> $R"
if [ "$R" = "OK" ]; then exit 0; fi

# 若 Windows 任务正在跑（大归档复制要 1-2 小时），等它跑完再判，避免误报
task_state(){ "$PS" -NoProfile -Command "(Get-ScheduledTask -TaskName 'OpenClaw-Backup-Copy').State" 2>/dev/null | tr -d '\r' | grep -qi '^Running' && echo running; }
state=$(task_state)
if [ -n "$state" ]; then
  say "task running, wait up to 45min"
  for i in $(seq 1 45); do
    sleep 60
    st=$(task_state)
    [ -z "$st" ] && break
  done
  R=$(judge); say "after wait -> $R"
  [ "$R" = "OK" ] && exit 0
fi

say "retry: trigger OpenClaw-Backup-Copy"
timeout 60 "$PS" -NoProfile -Command 'schtasks /Run /TN OpenClaw-Backup-Copy' >/dev/null 2>&1 || true
sleep 300
R2=$(judge); say "after retry -> $R2"
if [ "$R2" != "OK" ]; then
  notify "【备份复制异常】Windows 侧复制未完成：$R2（归档 $BASE）。本地 X/D 有副本；详情 X:\\openclaw-tools\\copy.log"
  exit 1
fi
say "recovered"
exit 0
