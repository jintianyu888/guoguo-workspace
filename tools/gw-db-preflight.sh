#!/bin/bash
LOG=/home/j/.openclaw/workspace/state/work/gw-db-preflight.log
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
bad=0
for f in /home/j/.openclaw/state/openclaw.sqlite /home/j/.openclaw/workspace/state/tasks/tasks.db; do
  out=$(python3 - "$f" <<'PY' 2>&1
import sqlite3,sys
p=sys.argv[1]
try:
    db=sqlite3.connect(p,timeout=10)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    r=db.execute("PRAGMA quick_check").fetchone()[0]
    print("OK" if r=="ok" else "BAD "+r[:60])
except Exception as e:
    print("ERR "+str(e)[:80])
PY
)
  say "$f -> $out"
  echo "$out" | grep -q '^OK' || bad=$((bad+1))
done
say "PREFLIGHT_BAD=$bad"
exit 0

