#!/bin/bash
set -u
SRC=/home/j/backup-stage/out-2026-12-12T10-08-20-openclaw-backup.tar.zst
LOG=/home/j/.openclaw/workspace/state/work/bk-ship-1212.log
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
B=$(basename "$SRC")
for DST in /mnt/x/openclaw-backups /mnt/d/openclaw-backups; do
  say "== rsync -> $DST"
  rsync -a --inplace --partial --append-verify "$SRC" "$DST/$B" >>"$LOG" 2>&1
  rc=$?
  s1=$(stat -c%s "$SRC"); s2=$(stat -c%s "$DST/$B" 2>/dev/null || echo 0)
  say "rc=$rc size_src=$s1 size_dst=$s2"
  [ "$s1" = "$s2" ] || say "SIZE_MISMATCH $DST"
done
say "== sha256"
h1=$(sha256sum "$SRC" | cut -d' ' -f1)
for DST in /mnt/x/openclaw-backups /mnt/d/openclaw-backups; do
  h2=$(sha256sum "$DST/$B" | cut -d' ' -f1)
  [ "$h1" = "$h2" ] && say "HASH_OK $DST $h1" || say "HASH_FAIL $DST $h1 vs $h2"
done
say "== DONE"
