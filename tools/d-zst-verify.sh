#!/bin/bash
set -uo pipefail
F=out-2026-12-12T10-08-20-openclaw-backup.tar.zst
LOG=/home/j/.openclaw/workspace/state/work/d-zst-verify.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
h(){ timeout 5400 dd if="$1" bs=8M iflag=fullblock 2>/dev/null | sha256sum | awk '{print $1}'; }
a=$(h "/mnt/d/openclaw-backups/$F"); b=$(h "/mnt/x/openclaw-backups/$F")
say "D=$a"; say "X=$b"
if [ -n "$a" ] && [ "$a" = "$b" ]; then
  say "MATCH → D 副本与 X 一致，D 这份删除（NAS/X/E 另有同份）"
  rm -f "/mnt/d/openclaw-backups/$F" && say "DELETED_D rc=0"
  df -h /mnt/d | tail -1 >> "$LOG"
else
  say "NO_MATCH 不删"
fi
echo DONE;
