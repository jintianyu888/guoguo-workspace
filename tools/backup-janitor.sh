#!/bin/bash
# backup-janitor.sh v1.0 —— 失败件/半成品自动清理
set -u
export PATH=/home/j/.npm-global/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
STAGE=${STAGE:-/home/j/backup-stage}   # 可覆盖，仅用于自测
TARGETS=${TARGETS:-"/mnt/x/openclaw-backups /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups /mnt/nas/archive/jinyu/openclaw-archives"}
LED="python3 $W/tools/backup-ledger.py"
LOG=$W/state/work/backup-janitor.log
say() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }
$LED scan >/dev/null 2>&1
out=$($LED janitor --hours 6 --apply 2>&1)
echo "$out" | while IFS= read -r l; do say "$l"; done
for f in "$STAGE"/*.tar.gz; do
  [ -f "$f" ] || continue
  m=$(( ( $(date +%s) - $(stat -c %Y "$f") ) / 60 ))
  if [ "$m" -gt 360 ]; then
    b=$(basename "$f"); s=$(stat -c %s "$f" 2>/dev/null || echo 0); ok=0; why=""; inflight=0
    # 2026-12-04 修：无同尺寸副本的暂存包一律不删
    # 2026-12-14 修（当日误删事故后）：仅 size 相等不算证据，必须有旁证；有在途 .part 一律保留
    for d in $TARGETS; do
      if [ -f "$d/$b.part" ]; then inflight=1; why="$d 有在途 .part"; continue; fi
      [ -f "$d/$b" ] || continue
      [ "$(stat -c %s "$d/$b" 2>/dev/null || echo 0)" = "$s" ] || continue
      sc="$d/$b.sha256"
      if [ -f "$sc" ] && [ -n "$(head -c 64 "$sc" | tr -cd "0-9a-f" | head -c 64)" ]; then
        ok=1; why="$d 有 sidecar"; break
      fi
      if gzip -t "$d/$b" 2>/dev/null; then ok=1; why="$d gzip -t 通过"; break; fi
      why="$d 同尺寸但无旁证"
    done
    if [ "$inflight" = "1" ]; then say "保留暂存 $b 龄 $((m/60))h（$why）"
    elif [ "$ok" = "1" ]; then rm -f "$f" && say "清暂存 $b 龄 $((m/60))h（$why）";
    else say "保留暂存 $b 龄 $((m/60))h（无可信旁证：$why）"; fi
  fi
done
$LED scan >/dev/null 2>&1
say OK 清理完成