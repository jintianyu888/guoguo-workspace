#!/bin/bash
set -u
LOG=/home/j/.openclaw/workspace/state/work/bk-run.log
B=2026-12-06T01-02-28.616+08-00-openclaw-backup.tar.gz
L=/mnt/x/openclaw-backups/$B
R=/mnt/nas/archive/jinyu/openclaw-archives/$B
echo "=== $(date '+%F %T') 12-06 补推后校验 ===" >> "$LOG"
if [ ! -f "$R" ]; then echo "❌ NAS 仍无 $B" >> "$LOG"; bash /home/j/.openclaw/workspace/tools/agent-msg.sh send main "12-06 备份补推仍未完成：NAS 无归档，需人工介入" >/dev/null 2>&1; exit 1; fi
LS=$(sha256sum "$L" | cut -d' ' -f1); RS=$(sha256sum "$R" | cut -d' ' -f1)
sz_l=$(stat -c%s "$L"); sz_r=$(stat -c%s "$R")
if [ "$LS" = "$RS" ] && [ "$sz_l" = "$sz_r" ]; then
  echo "$LS  $B" > "$R.sha256"
  echo "✅ 12-06 补推校验通过 $sz_r 字节 $LS" >> "$LOG"
  bash /home/j/.openclaw/workspace/tools/agent-msg.sh send main "12-06 备份补推已校验通过（$sz_r 字节，sha 一致）" >/dev/null 2>&1
else
  echo "❌ 12-06 校验不符 local=$LS/$sz_l remote=$RS/$sz_r" >> "$LOG"
  bash /home/j/.openclaw/workspace/tools/agent-msg.sh send main "12-06 备份补推完成但 sha 不符，需排查" >/dev/null 2>&1
fi