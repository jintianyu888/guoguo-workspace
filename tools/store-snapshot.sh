#!/bin/bash
# EH 存储区版本化快照：每个条目每日一个日期目录，硬链接增量，保留 14 天
# 2026-12-27 加固(#1120)：挂载点预检 / 空源前置保护 / rsync 退出码+dry-run 复核 /
#   失败不轮转 / 硬链接自检 / 非零退出（1=失败 3=挂载未就绪 4=已有实例在跑）
# 说明：源目录（scores/cooking-videos/script-mystery-media）正常应为非空；0 文件一律按异常拒绝快照。
set -uo pipefail
LOG=${SS_LOG:-/home/j/.openclaw/workspace/state/store-snapshot.log}
LOCK=${SS_LOCK:-/tmp/store-snapshot.lock}
SRCROOT=${SS_SRCROOT:-/mnt/e/openclaw-store}
ROOT=${SS_ROOT:-/mnt/h/openclaw-store}
SRC_MOUNT=${SS_SRC_MOUNT:-$(dirname "$SRCROOT")}
ROOT_MOUNT=${SS_ROOT_MOUNT:-$(dirname "$ROOT")}
KEEP=${SS_KEEP:-14}
MIN_AVAIL_KB=${SS_MIN_AVAIL_KB:-31457280}   # 目标盘至少留 30G 才开工（单条目快照 11G）
DATE=$(date +%Y%m%d)
FAIL=0

exec 9>"$LOCK"
flock -n 9 || { echo "$(date '+%F %T') 已有实例在跑，退出(rc=4)" >>"$LOG"; exit 4; }

# 挂载点预检：源盘/目标盘任一未挂载就整体中止（不做任何改动）
for M in "$SRC_MOUNT" "$ROOT_MOUNT"; do
  if ! mountpoint -q "$M"; then
    echo "$(date '+%F %T') ABORT 挂载点未就绪: $M（未做任何改动 rc=3）" >>"$LOG"
    exit 3
  fi
done

# 目标盘可用空间：统一预检一次（不足则整体中止）
AVAIL=$(df -Pk "$ROOT_MOUNT" 2>/dev/null | awk 'NR==2{print $4}')
if [ -z "${AVAIL:-}" ] || [ "$AVAIL" -lt "$MIN_AVAIL_KB" ]; then
  echo "$(date '+%F %T') ❌ ABORT 目标盘可用空间不足（avail_kb=${AVAIL:-?} < ${MIN_AVAIL_KB}）" >>"$LOG"
  exit 1
fi

echo "$(date '+%F %T') START pid=$$ date=$DATE avail_kb=$AVAIL" >>"$LOG"
ITEMS="scores cooking-videos script-mystery-media"
for IT in $ITEMS; do
  SRC="$SRCROOT/$IT"; OUT="$ROOT/$IT"
  if [ ! -d "$SRC" ]; then
    echo "$(date '+%F %T') ⚠️ $IT 源目录不存在，跳过" >>"$LOG"; FAIL=1; continue
  fi
  mkdir -p "$OUT"
  # .failed-* 隔离目录 2 天 TTL（只在本条目目录内找）
  find "$OUT" -maxdepth 1 -type d -name '.failed-*' -mtime +2 -exec rm -rf {} + 2>/dev/null || true
  if [ -f "$OUT/$DATE/.snapshot-done" ]; then
    echo "$(date '+%F %T') skip $IT $DATE (已完成)" >>"$LOG"; continue
  fi
  # 无完成标记的当天目录 = 上次中途失败留下的半成品，改名隔离后再重做
  if [ -d "$OUT/$DATE" ]; then
    if ! mv "$OUT/$DATE" "$OUT/.failed-$DATE-$(date +%s)-$$" 2>>"$LOG"; then
      echo "$(date '+%F %T') ❌ $IT $DATE 半成品改名失败，跳过该条目" >>"$LOG"; FAIL=1; continue
    fi
    echo "$(date '+%F %T') ⚠️ $IT $DATE 发现无标记半成品，已移开重做" >>"$LOG"
  fi
  # 空源前置保护：源目录计数失败或 0 文件 → 不跑 rsync --delete（防未挂载/权限异常清空）
  S=$(find "$SRC" -type f 2>/dev/null | wc -l); frc=$?
  if [ "$frc" -ne 0 ] || [ "${S:-0}" -le 0 ]; then
    echo "$(date '+%F %T') ❌ $IT $DATE 源目录计数异常(s=${S:-?} find_rc=$frc)，拒绝快照" >>"$LOG"; FAIL=1; continue
  fi
  PREV=$(ls -1d "$OUT"/20[0-9][0-9][0-9][0-9][0-9][0-9] 2>/dev/null | sort | tail -1)
  if [ -n "$PREV" ] && [ "$PREV" != "$OUT/$DATE" ]; then
    rsync -a --delete --link-dest="$PREV" --delay-updates --timeout=900 "$SRC/" "$OUT/$DATE/" >>"$LOG" 2>&1
  else
    rsync -a --delay-updates --timeout=900 "$SRC/" "$OUT/$DATE/" >>"$LOG" 2>&1
  fi
  RRC=$?
  D=$(find "$OUT/$DATE" -type f 2>/dev/null | wc -l); drc=$?
  SZ=$(du -sh "$OUT/$DATE" 2>/dev/null | cut -f1)
  # 复核：dry-run 再比一次（含 --delete），必须零差异才算数
  if [ -n "$PREV" ] && [ "$PREV" != "$OUT/$DATE" ]; then
    VOUT=$(rsync -ain --delete --link-dest="$PREV" "$SRC/" "$OUT/$DATE/" 2>&1); VRC=$?
  else
    VOUT=$(rsync -ain --delete "$SRC/" "$OUT/$DATE/" 2>&1); VRC=$?
  fi
  BAD=0
  case "$RRC" in 0|24) ;; *) BAD=1 ;; esac
  [ "$VRC" -ne 0 ] && BAD=1
  [ -n "$VOUT" ] && BAD=1
  [ "$drc" -ne 0 ] && BAD=1
  if [ "$BAD" -ne 0 ] || [ "$S" != "$D" ]; then
    echo "$(date '+%F %T') ❌ $IT $DATE 失败 rsync_rc=$RRC verify_rc=$VRC 文件 $D/$S 差异=$(printf '%s' "$VOUT" | wc -l) —— 隔离半成品，旧快照不轮转" >>"$LOG"
    [ -d "$OUT/$DATE" ] && mv "$OUT/$DATE" "$OUT/.failed-$DATE-$(date +%s)-$$" 2>/dev/null
    FAIL=1; continue
  fi
  [ "$RRC" -eq 24 ] && echo "$(date '+%F %T') ⚠️ $IT $DATE rsync rc=24（部分源文件消失），dry-run 复核零差异，按成功记" >>"$LOG"
  echo "$(date '+%F %T') ✅ $IT $DATE 文件 $D/$S 大小 $SZ" >>"$LOG"
  touch "$OUT/$DATE/.snapshot-done"
  # 硬链接自检（有上一份时）：无任何 nlink>1 文件 → 记 FULL_COPY 警告
  if [ -n "$PREV" ] && [ "$PREV" != "$OUT/$DATE" ]; then
    if [ -z "$(find "$OUT/$DATE" -type f ! -name '.snapshot-done' -links +1 2>/dev/null | head -1)" ]; then
      echo "$(date '+%F %T') ⚠️ $IT $DATE 未检出硬链接文件（FULL_COPY 全量拷贝）" >>"$LOG"
    fi
  fi
  # 轮转：只处理带 .snapshot-done 的 8 位日期目录；至少保留 KEEP 份
  GOOD=$(ls -1d "$OUT"/20[0-9][0-9][0-9][0-9][0-9][0-9] 2>/dev/null | while read -r d; do [ -f "$d/.snapshot-done" ] && echo "$d"; done | sort)
  N=$(printf '%s\n' "$GOOD" | grep -c . || true)
  if [ "$N" -gt "$KEEP" ]; then
    printf '%s\n' "$GOOD" | head -n $((N - KEEP)) | while read -r d; do rm -rf "$d"; echo "$(date '+%F %T') 🗑 $IT 清理 $d" >>"$LOG"; done
  fi
done
echo "$(date '+%F %T') END fail=$FAIL" >>"$LOG"
[ "$FAIL" -eq 0 ] && exit 0
exit 1
