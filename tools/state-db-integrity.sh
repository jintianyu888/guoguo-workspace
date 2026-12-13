#!/bin/bash
# state-db-integrity.sh —— 每日核对 state 库完整性（零 token）。2026-11-26 立
# 背景：11-21 与 11-26 两次 openclaw.sqlite 页级损坏，均由启动时 integrity_check 才发现
set -uo pipefail
export PATH=/usr/bin:/bin:/home/j/.npm-global/bin
W=/home/j/.openclaw/workspace
S=/home/j/.openclaw/state
LOG=$W/state/work/state-db-integrity.log
TMP=$(mktemp -d)
BAD=0
check(){
  src=$1; name=$(basename "$src")
  [ -f "$src" ] || { echo "SKIP $name 不存在" >> "$LOG"; return; }
  # 2026-11-29 修：禁止 cp 活库（WAL 下切出不一致副本 -> 假 BAD）。改用 sqlite3 在线备份 API。
  snap(){
    python3 - "$1" "$TMP/$name" <<PY
import sqlite3,sys
try:
    s=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True)
    d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()
    c=sqlite3.connect('file:'+sys.argv[2]+'?mode=ro',uri=True)
    print(c.execute('PRAGMA integrity_check').fetchone()[0]); c.close()
except Exception as e:
    print('ERR '+str(e))
PY
  }
  # 2026-12-13：大库（>500MB）不再整库快照+integrity_check——2GB lcm.db 会跑空/超时被误判 BAD。
  # 改为只读 quick_check(5)（实测 2GB 约 70s）；小库仍走快照 + integrity_check 全检。
  SZ=$(stat -c %s "$1" 2>/dev/null || echo 0)
  if [ "$SZ" -gt 524288000 ]; then
    out=$(timeout 300 python3 - "$1" <<'PYBIG' 2>&1 | tail -1
import sqlite3, sys
try:
    c = sqlite3.connect('file:' + sys.argv[1] + '?mode=ro', uri=True, timeout=30)
    print(c.execute('pragma quick_check(5)').fetchone()[0]); c.close()
except Exception as e:
    print('ERR ' + str(e))
PYBIG
)
    rc_big=$?
    [ "$rc_big" -eq 124 ] && out="TIMEOUT"
  else
    out=$(snap "$1"); rm -f "$TMP/$name"
  fi
  case "$out" in
    ok) : ;;
    *) out2=$(snap "$1"); rm -f "$TMP/$name"
       if [ "$out2" = "ok" ]; then out="ok(2nd)"; else out="$out2"; fi ;;
  esac
  case "$out" in
    ok|ok\(2nd\)) echo "OK $name $out" >> "$LOG" ;;
    *"missing from index"*|*"wrong # of entries in index"*)
       echo "BAD-INDEX $name -> $out（索引级不一致；用在线备份快照复验，仍BAD 才 REINDEX）" >> "$LOG"; BAD=1 ;;
    TIMEOUT|"") echo "WARN-UNKNOWN $name -> ${out:-empty}（校验未完成，非损坏证据；次日复验）" >> "$LOG" ;;
    *) echo "BAD-PAGE $name -> $out" >> "$LOG"; BAD=1 ;;
  esac

}
echo "=== $(date '+%F %T')" >> "$LOG"
check "$S/openclaw.sqlite"
check /home/j/.openclaw/lcm.db
check "$W/state/tasks/tasks.db"
# ===== 2026-12-02 增：写探针（只读检查抓不到 "disk I/O error 只写不读" 的故障）=====
echo "=== $(date '+%F %T') 写探针" >> "$LOG"
WFAILED=0
for f in "$S/openclaw.sqlite" /home/j/.openclaw/lcm.db "$W/state/tasks/tasks.db"; do
  [ -f "$f" ] || continue
  w=$(python3 - "$f" <<'PY' 2>&1
import sqlite3,sys,time
ok=False
for i in range(3):
    try:
        db=sqlite3.connect(sys.argv[1],timeout=10)
        db.execute("BEGIN IMMEDIATE"); db.execute("ROLLBACK"); db.close()
        print("WOK"); ok=True; break
    except Exception as e:
        m=str(e).lower()
        if ("locked" in m or "busy" in m) and i<2:
            time.sleep(3); continue
        if "locked" in m or "busy" in m:
            print("WLOCK "+str(e)[:110])
        else:
            print("WFAIL "+str(e)[:110])
        break
PY
)
  echo "WRITE $(basename "$f") -> $w" >> "$LOG"
  case "$w" in WFAIL*) WFAILED=1;; WLOCK*) WLOCKED=1;; esac
done
# 2026-12-04：SQLite "database is locked" 是瞬时锁竞争（state-backup/插件写），不等于库坏，不触发自愈重启
if [ "$WFAILED" = "0" ] && [ "${WLOCKED:-0}" = "1" ]; then
  echo "$(date '+%F %T') 写探针遇到瞬时锁（重试 3 次仍锁），按瞬时处理，不计失败" >> "$LOG"
fi
if [ "$WFAILED" = "1" ]; then
  bash "$W/tools/notify.sh" --alert "【DB写探针】网关数据库写入失败（disk I/O 类），需要重启网关自愈；详见 $LOG" >/dev/null 2>&1
  echo "$(date '+%F %T')" >> "$W/state/work/db-write-fail.flag"
  # 2026-12-02：连续 2 次（≈60 分钟）写失败 → 自动重启网关自愈；30 分钟节流防抖
  # 只统计 45 分钟内的失败，过期记录自动作废（避免两次相隔一小时的偶发被凑成"连续"）
  n=$(awk -v cut="$(date -d '-45 min' '+%F %T')" '$0 >= cut' "$W/state/work/db-write-fail.flag" 2>/dev/null | grep -c . || echo 0)
  [ "${n:-0}" -eq 0 ] && : > "$W/state/work/db-write-fail.flag"
  last=$(stat -c %Y "$W/state/work/.db-write-restart" 2>/dev/null || echo 0)
  now=$(date +%s)
  if [ "$n" -ge 2 ] && [ $((now-last)) -ge 1800 ]; then
    echo "$(date '+%F %T') auto-restart gateway (writefail=$n)" >> "$LOG"
    touch "$W/state/work/.db-write-restart"
    : > "$W/state/work/db-write-fail.flag"
    systemctl --user restart openclaw-gateway >> "$LOG" 2>&1
  fi
  exit 1
fi

rm -rf "$TMP"
if [ "$BAD" = "1" ]; then
  tail -8 "$LOG" > /tmp/sdb.txt
  bash "$W/tools/notify.sh" "【state 库巡检】发现损坏：$(grep '^BAD' "$LOG" | tail -3 | tr '\n' ';')" >/dev/null 2>&1
  exit 1
fi
exit 0
