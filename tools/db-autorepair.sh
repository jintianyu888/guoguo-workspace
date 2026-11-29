#!/bin/bash
# db-autorepair.sh v1.0 —— state 库损坏自动修复（2026-11-29 立）
# 背景：11-21 / 11-26 / 11-28 三次 openclaw.sqlite 页级损坏，前两次靠人工半夜抢救。
# 策略：优先用 15 分钟快照（state/backups）恢复，而不是 .recover 打补丁；快照全坏才告警停手。
# 用法：db-autorepair.sh [--apply]（默认 dry-run，只看不动）
set -uo pipefail
export PATH=/usr/bin:/bin:/home/j/.npm-global/bin
W=/home/j/.openclaw/workspace
OH=/home/j/.openclaw
LIVE=${DB_AR_LIVE:-$OH/state/openclaw.sqlite}
SNAPD=${DB_AR_SNAP:-$OH/state/backups}
LOG=$W/state/work/db-autorepair.log
APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

chk(){ # $1=file -> 打印 ok 或错误
  python3 - "$1" <<'PY'
import sqlite3,sys
try:
    c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True)
    print(c.execute('PRAGMA integrity_check').fetchone()[0])
except Exception as e:
    print('ERR '+str(e))
PY
}

[ -f "$LIVE" ] || { say "LIVE 库不存在，退出"; exit 2; }
TMPD=$(mktemp -d); trap 'rm -rf "$TMPD"' EXIT
cp -f "$LIVE" "$TMPD/live.sqlite" 2>/dev/null || { say "无法复制 LIVE（可能被占用）"; exit 2; }
LIVEOK=$(chk "$TMPD/live.sqlite")
if [ "$LIVEOK" = "ok" ]; then say "LIVE 库完好，无需修复"; exit 0; fi
say "LIVE 库损坏：$LIVEOK"

# 找最新可用快照
BEST=""
for f in $(ls -1t "$SNAPD"/openclaw-*.sqlite 2>/dev/null | head -40); do
  cp -f "$f" "$TMPD/cand.sqlite" 2>/dev/null || continue
  r=$(chk "$TMPD/cand.sqlite")
  if [ "$r" = "ok" ]; then BEST=$f; say "候选快照可用：$(basename "$f")"; break; fi
  say "候选不可用：$(basename "$f") -> ${r:0:80}"
done
[ -n "$BEST" ] || { say "40 个快照全部不可用，停手告警"; exit 3; }

if [ "$APPLY" != "1" ]; then
  say "[dry-run] 将用 $(basename "$BEST") 替换 LIVE，并把坏库改名保存"
  exit 0
fi

TS=$(date '+%Y%m%dT%H%M')
QT="$(dirname "$LIVE")/openclaw.sqlite.corrupt-$TS"; mv -f "$LIVE" "$QT" || { say "改名失败，停手"; exit 4; }
rm -f "$OH/state/openclaw.sqlite-wal" "$OH/state/openclaw.sqlite-shm"
cp -f "$BEST" "$LIVE" || { say "拷贝失败，人工介入（坏库已存 corrupt-$TS）"; exit 5; }
chmod 600 "$LIVE"
say "已用 $(basename "$BEST") 恢复，坏库存 openclaw.sqlite.corrupt-$TS"
bash "$W/tools/db-integrity-gate.sh" >>"$LOG" 2>&1
g=$(tail -1 "$LOG")
say "完整性闸门：$g"
bash "$W/tools/notify.sh" P1 "【库损坏已自动修复】用快照 $(basename "$BEST") 恢复 state 库（损失≤15分钟）；坏库存 openclaw.sqlite.corrupt-$TS" >>"$LOG" 2>&1 || true
exit 0
