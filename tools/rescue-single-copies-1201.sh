#!/bin/bash
# 2026-12-01 单副本抢救：把只剩 NAS 一份的归档复制到 H（冷盘）
# 只读源、只写目标，不删任何东西
LOG=/home/j/.openclaw/workspace/state/work/rescue-single-1201.log
NAS=/mnt/nas/archive/jinyu/openclaw-archives
H=/mnt/h/openclaw-backups
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
LIST=(
"$NAS/2026-11-22T01-01-51.920+08-00-openclaw-backup.tar.gz"
"$NAS/2026-11-20T01-02-26.454+08-00-openclaw-backup.tar.gz"
"$NAS/2026-11-15T12-25-18.838+08-00-openclaw-backup.tar.gz"
"$NAS/2026-10-31T01-01-33.010+08-00-openclaw-backup.tar.gz"
"$NAS/_quarantine/20261124-0510/2026-11-18T01-02-10.638+08-00-openclaw-backup.tar.gz"
)
say "== START 抢救 $(hostname)"
for src in "${LIST[@]}"; do
  [ -f "$src" ] || { say "MISS $src"; continue; }
  b=$(basename "$src"); sz=$(stat -c%s "$src")
  dst="$H/$b"
  for try in 1 2 3; do
    rsync -a --partial --append-verify --inplace "$src" "$dst.part" >> "$LOG" 2>&1
    if [ "$(stat -c%s "$dst.part" 2>/dev/null)" = "$sz" ]; then
      mv -f "$dst.part" "$dst" && { say "OK $b $sz"; break; }
    fi
    say "RETRY$try $b $(stat -c%s "$dst.part" 2>/dev/null)/$sz"; sleep 10
  done
done
say "== DONE"
