#!/bin/bash
# OpenClaw state DB guard: verified hourly snapshots + preflight auto-restore
set -u
export PATH=/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin
STATE=/home/j/.openclaw/state
DB=$STATE/openclaw.sqlite
SNAP=$STATE/db-snapshots
SQLITE=/home/j/.local/bin/sqlite3
LOG=/home/j/.openclaw/workspace/state/db-guard.log
KEEP=24

log(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

check(){ "$SQLITE" "$1" "pragma integrity_check;" 2>/dev/null | head -1 | grep -qx 'ok'; }

mkdir -p "$SNAP"

case "${1:-}" in
  snapshot)
    [ -x "$SQLITE" ] || { log "snapshot: sqlite3 missing"; exit 1; }
    [ -f "$DB" ] || { log "snapshot: db missing"; exit 1; }
    ts=$(date '+%Y%m%d-%H%M')
    tmp="$SNAP/.tmp-$ts.sqlite"
    rm -f "$tmp"
    if ! "$SQLITE" "$DB" ".backup $tmp" 2>>"$LOG"; then
      log "snapshot: backup failed $ts"; rm -f "$tmp"; exit 1
    fi
    if check "$tmp"; then
      mv "$tmp" "$SNAP/$ts.sqlite"
      log "snapshot: ok $ts bytes=$(stat -c%s "$SNAP/$ts.sqlite")"
    else
      log "snapshot: integrity FAILED $ts"; rm -f "$tmp"; exit 1
    fi
    ls -1t "$SNAP"/*.sqlite 2>/dev/null | tail -n +$((KEEP+1)) | xargs -r rm -f
    ;;
  preflight)
    [ -x "$SQLITE" ] || exit 0
    [ -f "$DB" ] || exit 0
    # 2026-12-02 加：WAL 清理 + 写探针（只读 integrity_check 抓不到 disk I/O 写失败，12-02 19:15 事故）
    "$SQLITE" "$DB" "pragma wal_checkpoint(truncate);" >>"$LOG" 2>&1
    if python3 /home/j/.openclaw/workspace/tools/db-write-probe.py >>"$LOG" 2>&1; then
      log "preflight: write-probe ok"
    else
      log "preflight: write-probe FAILED"
      bash /home/j/.openclaw/workspace/tools/notify.sh --alert "网关启动前写探针失败（DB 只读可写不可），已记录，将在运行期 30 分钟巡检继续盯" >/dev/null 2>&1 || true
    fi
    if check "$DB"; then exit 0; fi
    log "preflight: integrity FAILED on live db"
    for s in $(ls -1t "$SNAP"/*.sqlite 2>/dev/null); do
      if check "$s"; then
        mv "$DB" "$STATE/openclaw.sqlite.corrupt-$(date '+%Y%m%dT%H%M')"
        rm -f "$STATE/openclaw.sqlite-wal" "$STATE/openclaw.sqlite-shm"
        cp "$s" "$DB" && chmod 600 "$DB"
        log "preflight: restored from $s"
        exit 0
      fi
    done
    log "preflight: no usable snapshot, leaving db as-is"
    exit 0
    ;;
  *)
    echo "usage: $0 snapshot|preflight"; exit 2
    ;;
esac
