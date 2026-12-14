#!/bin/bash
set -uo pipefail
SRC=/mnt/nas/archive/jinyu/openclaw-archives/2026-12-14T01-02-48.204+08-00-openclaw-backup.tar.gz
D=/mnt/x/openclaw-backups
B=$(basename "$SRC")
P="$D/$B.part"; F="$D/$B"
LOG=/home/j/.openclaw/workspace/state/work/x-resume2-20261214.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
SIZE=$(stat -c%s "$SRC"); say "源(NAS) 大小=$SIZE 现有 part=$(stat -c%s "$P" 2>/dev/null || echo 0)"
for i in 1 2 3; do
  rsync -a --append --inplace "$SRC" "$P" >>"$LOG" 2>&1
  got=$(stat -c%s "$P" 2>/dev/null || echo 0)
  say "第 $i 次后 part=$got"
  [ "$got" = "$SIZE" ] && break
  sleep 20
done
got=$(stat -c%s "$P" 2>/dev/null || echo 0)
[ "$got" = "$SIZE" ] || { say "仍不完整，保留 .part"; exit 4; }
say "大小齐，gzip -t 校验（约 10-30 分钟）…"
if gzip -t "$P" 2>>"$LOG"; then
  mv -f "$P" "$F" && say "gzip OK，已就位 $F"
  say DONE
else
  say "gzip 校验失败：前缀可能损坏，需整份重拷"
  exit 5
fi
