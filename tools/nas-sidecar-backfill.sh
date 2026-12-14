#!/bin/bash
# nas-sidecar-backfill.sh —— 给 NAS 归档补 .sha256 旁证（2026-12-14）
# 安全：只写 sidecar，不动归档本体；哈希用 dd 管道算，核对字节数。
set -uo pipefail
DEST=${DEST:-/mnt/nas/archive/jinyu/openclaw-archives}
LOG=/home/j/.openclaw/workspace/state/work/nas-sidecar.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
shopt -s nullglob
if [ "$#" -gt 0 ]; then
  FILES=()
  for n in "$@"; do FILES+=("$DEST/$n"); done
else
  FILES=("$DEST"/*.tar.gz)
fi
for f in "${FILES[@]}"; do
  B=$(basename "$f")
  [ -f "$DEST/$B.sha256" ] && continue
  S=$(stat -c%s "$f" 2>/dev/null || echo 0)
  [ "$S" -gt 0 ] || continue
  say "计算 $B ($S 字节)…"
  E=/tmp/.bf.$$; rm -f "$E"
  H=$(timeout 5400 dd if="$f" bs=8M iflag=fullblock 2>"$E" | sha256sum 2>/dev/null | awk '{print $1}')
  R=$(stat -c%s "$f" 2>/dev/null || echo 0)
  case "${H:-}" in ""|*[!0-9a-f]*) say "❌ $B 哈希无效"; continue;; esac
  [ "$R" = "$S" ] || { say "❌ $B 读取字节不符 $R/$S"; continue; }
  printf '%s  %s\n' "$H" "$B" > "$DEST/$B.sha256.tmp" || { say "❌ $B 写 tmp 失败"; continue; }
  sync "$DEST/$B.sha256.tmp" 2>/dev/null
  [ "$(awk '{print $1}' "$DEST/$B.sha256.tmp")" = "$H" ] || { say "❌ $B 复读不符"; continue; }
  mv -f "$DEST/$B.sha256.tmp" "$DEST/$B.sha256" && sync "$DEST" 2>/dev/null || true
  say "✅ $B sidecar 已写"
done
say DONE
