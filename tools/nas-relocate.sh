#!/bin/bash
# NAS 腾挪 v1（2026-12-02 主公批准清理）：把 NAS 上"别处没有"的旧全量归档搬到 H 盘，
# 验证同尺寸后才从 NAS 移入 _trash（可回滚），目标是给新归档腾出 ≥250G。
set -u
W=/home/j/.openclaw/workspace
LOG=$W/state/work/nas-relocate.log
SRC=/mnt/nas/archive/jinyu/openclaw-archives
DST=/mnt/h/openclaw-backups
TRASH=$SRC/_trash/$(date +%Y%m%d-%H%M)
mkdir -p "$DST" "$TRASH"
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
for b in 2026-10-31T01-01-33.010+08-00-openclaw-backup.tar.gz 2026-11-15T12-25-18.838+08-00-openclaw-backup.tar.gz; do
  s="$SRC/$b"
  [ -f "$s" ] || { say "跳过（不存在）$b"; continue; }
  if [ -f "$DST/$b" ] && [ "$(stat -c %s "$DST/$b")" = "$(stat -c %s "$s")" ]; then
    say "H 已有同尺寸副本: $b"
  else
    say "开始复制 $b ($(stat -c %s "$s") 字节)"
    rsync -a --partial --inplace "$s" "$DST/" >> "$LOG" 2>&1
    if [ "$(stat -c %s "$DST/$b" 2>/dev/null || echo 0)" != "$(stat -c %s "$s")" ]; then
      say "复制尺寸不符，放弃移动 $b"; continue
    fi
    say "复制完成并校验尺寸一致: $b"
  fi
  mv "$s" "$TRASH/" && say "已移入 NAS _trash: $b"
done
df -h /mnt/nas | tail -1 >> "$LOG"
say "== 结束"

