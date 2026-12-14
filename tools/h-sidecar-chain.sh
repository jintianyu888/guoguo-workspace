#!/bin/bash
set -u
W=/home/j/.openclaw/workspace
N=2026-12-14T01-02-48.204+08-00-openclaw-backup.tar.gz
while systemctl --user is-active --quiet oc-e-sidecar-1214.service; do sleep 20; done
bash "$W/tools/sidecar-write.sh" /mnt/h/openclaw-backups "$N"
# 四份 sidecar 哈希对比（便宜且足够：X 已被 gzip -t 验证过）
{
  echo "[$(date '+%F %T')] 四份 sidecar 对比"
  for d in /mnt/nas/archive/jinyu/openclaw-archives /mnt/x/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups; do
    echo "$d: $(awk '{print $1}' "$d/$N.sha256" 2>/dev/null || echo MISSING)"
  done
} | tee -a "$W/state/work/sidecar-write.log"
echo DONE_H_AND_COMPARE
