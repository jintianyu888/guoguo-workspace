#!/bin/bash
# 修 12-14 X 副本：先验 NAS 完整 → rsync 到 X（新 mtime，防 janitor 误删）→ 验 → 改名
set -uo pipefail
SRC=/mnt/nas/archive/jinyu/openclaw-archives/2026-12-14T01-02-48.204+08-00-openclaw-backup.tar.gz
D=/mnt/x/openclaw-backups
B=$(basename "$SRC"); P="$D/$B.part"; F="$D/$B"
LOG=/home/j/.openclaw/workspace/state/work/x-restore3-20261214.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
SIZE=$(stat -c%s "$SRC" 2>/dev/null) || { say "NAS 源缺失"; exit 2; }
say "NAS 源大小=$SIZE，先做 gzip -t 完整性校验…"
if ! gzip -t "$SRC" 2>>"$LOG"; then say "NAS 副本 gzip 校验失败，必须重打备份"; exit 3; fi
say "NAS 副本 gzip OK"
rm -f "$P"
for i in 1 2 3; do
  rsync --inplace --append-verify --no-times --no-perms --no-owner --no-group "$SRC" "$P" >>"$LOG" 2>&1
  got=$(stat -c%s "$P" 2>/dev/null || echo 0)
  say "第 $i 次复制后 $got/$SIZE"
  [ "$got" = "$SIZE" ] && break
  sleep 30
done
got=$(stat -c%s "$P" 2>/dev/null || echo 0)
[ "$got" = "$SIZE" ] || { say "复制不完整，保留 .part"; exit 4; }
touch "$P"   # 刷新 mtime，避免 janitor 按龄误删
say "gzip -t 校验 X 副本…"
if gzip -t "$P" 2>>"$LOG"; then
  mv -f "$P" "$F" && touch "$F" && say "已就位 $F" && say DONE
else
  say "X 副本 gzip 失败"; exit 5
fi
