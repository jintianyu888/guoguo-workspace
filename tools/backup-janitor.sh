#!/bin/bash
# backup-janitor.sh v1.0 —— 失败件/半成品自动清理
set -u
export PATH=/home/j/.npm-global/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
LED="python3 $W/tools/backup-ledger.py"
LOG=$W/state/work/backup-janitor.log
say() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }
$LED scan >/dev/null 2>&1
out=$($LED janitor --hours 6 --apply 2>&1)
echo "$out" | while IFS= read -r l; do say "$l"; done
for f in /home/j/backup-stage/*.tar.gz; do
  [ -f "$f" ] || continue
  m=$(( ( $(date +%s) - $(stat -c %Y "$f") ) / 60 ))
  if [ "$m" -gt 360 ]; then
    b=$(basename "$f"); s=$(stat -c %s "$f" 2>/dev/null || echo 0); ok=0
    # 2026-12-04 修：无同尺寸副本的暂存包一律不删（12-04 曾把当晚唯一完整包删掉）
    for d in /mnt/x/openclaw-backups /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups /mnt/nas/archive/jinyu/openclaw-archives; do
      [ -f "$d/$b" ] && [ "$(stat -c %s "$d/$b" 2>/dev/null || echo 0)" = "$s" ] && ok=1
    done
    if [ "$ok" = "1" ]; then rm -f "$f" && say "清暂存 $b 龄 $((m/60))h（别处已有同尺寸副本）";
    else say "保留暂存 $b 龄 $((m/60))h（无同尺寸副本，不删）"; fi
  fi
done
$LED scan >/dev/null 2>&1
say OK 清理完成