#!/bin/bash
set -uo pipefail
W=/home/j/.openclaw/workspace
N=2026-12-15T01-02-23.544+08-00-openclaw-backup.tar.gz
LOG=$W/state/work/sidecar-write.log
nice -n 19 ionice -c3 bash "$W/tools/sidecar-write.sh" /mnt/x/openclaw-backups "$N"
nice -n 19 ionice -c3 bash "$W/tools/sidecar-write.sh" /mnt/d/openclaw-backups "$N"
{
  echo "[$(date '+%F %T')] 12-15 边车对比（含 NAS 参照）"
  for d in /mnt/nas/archive/jinyu/openclaw-archives /mnt/x/openclaw-backups /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups; do
    echo "$d: $(awk '{print $1}' "$d/$N.sha256" 2>/dev/null || echo MISSING)"
  done
} >> "$LOG"
echo DONE_XD_SIDECAR
