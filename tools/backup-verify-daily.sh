#!/usr/bin/env bash
# backup-verify-daily.sh v1.0 (2026-12-17) — 每日分块校验（只读，不改不删备份）
# 方案: docs/方案-每日分块校验定时-20261217-v2.md
# 用法: backup-verify-daily.sh [--disk e|d|h|x] [--root DIR] [--drill] [--ignore-busy]
# 退出码: 0=ok/跳过  1=校验坏/拒写  2=工具错  3=超时
set -u

W=/home/j/.openclaw/workspace
SV=$W/tools/sidecar-verify.py
AM=$W/tools/agent-msg.sh

DISK=e; ROOT=""; DRILL=0; IGNORE_BUSY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --disk) DISK="${2:-e}"; shift 2;;
    --root) ROOT="${2:-}"; shift 2;;
    --drill) DRILL=1; shift;;
    --ignore-busy) IGNORE_BUSY=1; shift;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done

if [ "$DRILL" = 1 ]; then
  LOG=$W/state/work/backup-verify-daily.drill.log
  STATE=$W/state/work/backup-verify-state.drill.json
  STABLE_WAIT=${BKVERIFY_STABLE_WAIT:-1}
  RETRY_DELAY=${BKVERIFY_RETRY_DELAY:-1}
  MAX_RETRIES=${BKVERIFY_MAX_RETRIES:-3}
else
  LOG=$W/state/work/backup-verify-daily.log
  STATE=$W/state/work/backup-verify-state.json
  STABLE_WAIT=${BKVERIFY_STABLE_WAIT:-60}
  RETRY_DELAY=${BKVERIFY_RETRY_DELAY:-900}
  MAX_RETRIES=${BKVERIFY_MAX_RETRIES:-3}
fi
LOCK=$W/state/work/backup-verify.lock
BKLOCK=$W/state/work/.backup.lock
MLOCK=$W/state/work/manifest.lock
is_busy(){
  if [ -f "$BKLOCK" ] && ! ( exec 8<"$BKLOCK"; flock -n 8 ) 2>/dev/null; then return 0; fi
  if [ -f "$MLOCK" ] && ! ( exec 7<"$MLOCK"; flock -n 7 ) 2>/dev/null; then return 0; fi
  return 1
}
PENDING=$W/state/work/backup-verify-alert-pending.txt

log(){ printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }

case "$DISK" in
  e) DEFROOT=/mnt/e/openclaw-backups;;
  d) DEFROOT=/mnt/d/openclaw-backups;;
  h) DEFROOT=/mnt/h/openclaw-backups;;
  x) DEFROOT=/mnt/x/openclaw-backups;;
  *) DEFROOT="";;
esac
[ -n "$ROOT" ] || ROOT="$DEFROOT"

# 上次未送达的告警，补发一次
if [ "$DRILL" != 1 ] && [ -s "$PENDING" ]; then
  if bash "$AM" send main "$(cat "$PENDING")" >/dev/null 2>&1; then rm -f "$PENDING"; log "pending_alert_resent"; fi
fi

# 1) 启动闸：E 10:55-11:05；D/H/X 11:35-11:45（闸末前没启动记 skipped_late）
case "$DISK" in
  e) GSTART=655; GEND=665;;
  *) GSTART=695; GEND=705;;
esac
if [ "$DRILL" != 1 ]; then
  NOWM=$((10#$(date +%H) * 60 + 10#$(date +%M)))
  if [ "$NOWM" -lt "$GSTART" ] || [ "$NOWM" -ge "$GEND" ]; then log "skipped_late disk=$DISK time=$(date +%H%M)"; exit 0; fi
fi

# 2) 全局单任务锁
exec 9>"$LOCK"
if ! flock -n 9; then log "skipped_lock_held disk=$DISK"; exit 0; fi

# 3) 备份在跑就退避（flock 试占 .backup.lock，只读）
if [ "$IGNORE_BUSY" != 1 ]; then
  tries=0
  while :; do
    if ! is_busy; then break; fi
    if [ "$DRILL" = 1 ]; then
      if [ "$tries" -ge "$MAX_RETRIES" ]; then log "skipped_backup_busy disk=$DISK retries=$tries"; exit 0; fi
      tries=$((tries+1)); sleep "$RETRY_DELAY"; continue
    fi
    NOWM=$((10#$(date +%H) * 60 + 10#$(date +%M)))
    if [ "$NOWM" -ge "$GEND" ]; then log "skipped_late disk=$DISK time=$(date +%H%M) reason=lock_busy"; exit 0; fi
    REM=$(( (GEND - NOWM) * 60 - 10#$(date +%S) ))
    STEP=$RETRY_DELAY; [ "$REM" -lt "$STEP" ] && STEP=$REM; [ "$STEP" -lt 1 ] && STEP=1
    tries=$((tries+1)); sleep "$STEP"
  done
fi

# 4) 挂载点
if [ ! -d "$ROOT" ]; then log "skipped_mount_missing disk=$DISK root=$ROOT"; exit 0; fi

# 5) 选最新归档
F=$(find "$ROOT" -maxdepth 1 -type f \( -name '*.tar.gz' -o -name '*.tar.zst' \) -printf '%T@ %p\n' 2>/dev/null | sort -n | tail -1 | cut -d' ' -f2-)
if [ -z "$F" ]; then log "skipped_no_file disk=$DISK root=$ROOT"; exit 0; fi

# 6) 半成品判定：sha256 同名件 + 足够旧 + 60s 两次 size/mtime 一致
if [ ! -f "$F.sha256" ]; then log "skipped_no_sha256 disk=$DISK file=$F"; exit 0; fi
AGE=$(( $(date +%s) - $(stat -c %Y "$F") ))
if [ "$AGE" -lt 1800 ] && [ "$DRILL" != 1 ]; then log "skipped_too_new disk=$DISK file=$F age_s=$AGE"; exit 0; fi
S1=$(stat -c '%s:%Y' "$F"); sleep "$STABLE_WAIT"; S2=$(stat -c '%s:%Y' "$F")
if [ "$S1" != "$S2" ]; then log "skipped_unstable disk=$DISK file=$F"; exit 0; fi

# 7) 当日同文件已验过则跳过
ALREADY=$(python3 -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: d={}
print("1" if d.get("file")==sys.argv[2] and d.get("size_mtime")==sys.argv[3] and d.get("date")==sys.argv[4] else "0")' "$STATE" "$F" "$S2" "$(date +%F)")
if [ "$ALREADY" = "1" ]; then log "skipped_already_verified disk=$DISK file=$F"; exit 0; fi

# 8) 基线有无 → check / make
KEY=$(printf '%s' "$F" | sed 's#^/##; s#/#__#g')
BLOCKS=$W/state/blocks/$KEY.blocks.json
OP=check; [ -f "$BLOCKS" ] || OP=make
TOUT=5400; [ "$DRILL" = 1 ] && TOUT=300
T0=$(date +%s)
OUT=$(timeout "$TOUT" python3 "$SV" "$OP" "$F" --block 64M 2>&1); RC=$?
if [ "$RC" = "2" ]; then sleep 5; OUT=$(timeout "$TOUT" python3 "$SV" "$OP" "$F" --block 64M 2>&1); RC=$?; fi
EL=$(( $(date +%s) - T0 ))

case "$RC" in
  0) VERDICT=ok;;
  1) VERDICT=bad;;
  2) VERDICT=toolerr;;
  3|124|137) VERDICT=timeout;;
  *) VERDICT=unknown;;
esac
TAIL=$(printf '%s' "$OUT" | tail -2 | tr '\n' ' ' | cut -c1-200)
log "op=$OP verdict=$VERDICT rc=$RC elapsed_s=$EL disk=$DISK file=$F out=$TAIL"

# 9) state 原子写（tmp+rename）
python3 -c 'import json,sys,os
p=sys.argv[1]; d=json.loads(sys.argv[2]); t=p+".tmp"
open(t,"w").write(json.dumps(d,ensure_ascii=False)+"\n"); os.replace(t,p)' "$STATE" "{\"date\":\"$(date +%F)\",\"ts\":\"$(date '+%F %T')\",\"disk\":\"$DISK\",\"file\":\"$F\",\"size_mtime\":\"$S2\",\"op\":\"$OP\",\"rc\":$RC,\"verdict\":\"$VERDICT\",\"elapsed_s\":$EL}"

# 10) 异常只报果果（agent-msg），失败留 pending
if [ "$VERDICT" != "ok" ]; then
  P=""; [ "$DRILL" = 1 ] && P="【演练】"
  MSG="${P}【备份校验·每日】verdict=$VERDICT rc=$RC op=$OP disk=$DISK file=$F elapsed_s=$EL 日志=$LOG 输出=$TAIL"
  if ! bash "$AM" send main "$MSG" >/dev/null 2>&1; then
    printf '%s\n' "$MSG" >> "$PENDING"
  fi
fi

# 11) 基线数量提示（只列不删）
N=$(ls "$W/state/blocks" 2>/dev/null | grep -c "^$(printf '%s' "$ROOT" | sed 's#^/##; s#/#__#g')__")
log "blocks_retention_note root=$ROOT count=$N (list-only, no delete)"

case "$VERDICT" in
  ok) exit 0;;
  bad) exit 1;;
  toolerr) exit 2;;
  timeout) exit 3;;
  *) exit 2;;
esac
