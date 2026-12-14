#!/bin/bash
set -uo pipefail
S=/home/j/backup-stage/2026-12-14T01-02-48.204+08-00-openclaw-backup.tar.gz
D=/mnt/x/openclaw-backups
B=$(basename "$S")
P="$D/$B.part"; F="$D/$B"
LOG=/home/j/.openclaw/workspace/state/work/x-resume-20261214.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
[ -f "$S" ] || { say "源缺失"; exit 2; }
SIZE=$(stat -c%s "$S")
off=$(stat -c%s "$P" 2>/dev/null || echo 0)
say "续传开始 源=$SIZE 已有=$off"
if [ "$off" -lt "$SIZE" ]; then
  if ! dd if="$S" of="$P" bs=8M skip="$off" seek="$off" iflag=skip_bytes oflag=seek_bytes conv=notrunc status=none; then
    say "dd 失败 off=$(stat -c%s "$P" 2>/dev/null)"; exit 3
  fi
fi
got=$(stat -c%s "$P" 2>/dev/null || echo 0)
say "续传结束 目标=$got/$SIZE"
[ "$got" = "$SIZE" ] || { say "大小不符，保留 .part"; exit 4; }
say "校验 sha256（源与 X 副本）…"
h1=$(sha256sum "$S" | cut -d' ' -f1); h2=$(sha256sum "$P" | cut -d' ' -f1)
say "源=$h1"; say "X =$h2"
[ "$h1" = "$h2" ] || { say "哈希不符，拒绝改名"; exit 5; }
mv -f "$P" "$F" && say "已就位 $F"
gzip -t "$F" && say "gzip -t OK" || { say "gzip 校验失败"; exit 6; }
say "DONE"
