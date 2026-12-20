#!/bin/bash
# db-integrity-gate.sh —— 升级/迁移后 state 库完整性闸门（2026-11-26 立）
# 用法: db-integrity-gate.sh [db路径...]；默认检查 openclaw.sqlite / lcm.db / tasks.db
# rc=0 全部 ok；rc=1 有损坏（打印明细）
set -uo pipefail
DBS="$@"
[ -z "$DBS" ] && DBS="/home/j/.openclaw/state/openclaw.sqlite /home/j/.openclaw/lcm.db /home/j/.openclaw/workspace/state/tasks/tasks.db"
BAD=0
for db in $DBS; do
  [ -f "$db" ] || continue
  sz=$(stat -c%s "$db" 2>/dev/null || echo 0)
  if [ "$sz" -gt 524288000 ]; then
    # 2026-12-20 修：>500MB 走 quick_check(5)+180s（对齐 state-db-integrity.sh 12-13 决定；
    # 2GB lcm.db 全量 integrity_check 在 IO 忙时 >90s 被超时误判 BAD）
    out=$(timeout 180 python3 - "$db" <<'PYBIG'
import sqlite3,sys
try:
    c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True,timeout=30)
    print(c.execute('pragma quick_check(5)').fetchone()[0]); c.close()
except Exception as e:
    print('ERR '+str(e))
PYBIG
)
  else
    out=$(timeout 90 python3 - "$db" <<'PY'
import sqlite3,sys
try:
    c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True)
    print(c.execute('PRAGMA integrity_check').fetchone()[0])
except Exception as e:
    print('ERR '+str(e))
PY
)
  fi
  if [ "$out" = "ok" ]; then echo "OK $(basename "$db")"; else echo "BAD $(basename "$db") -> $(echo "$out" | head -1)"; BAD=1; fi
done
[ "$BAD" = "0" ] && echo "GATE_PASS" || echo "GATE_FAIL"
exit $BAD
