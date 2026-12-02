#!/usr/bin/env python3
"""DB 写探针：真写一次（BEGIN IMMEDIATE + ROLLBACK），抓 disk I/O / SQLITE_IOERR"""
import sqlite3, sys, time, json
DBS = ["/home/j/.openclaw/state/openclaw.sqlite",
       "/home/j/.openclaw/workspace/state/tasks/tasks.db"]
bad = []
for p in DBS:
    try:
        db = sqlite3.connect(p, timeout=5)
        db.execute("BEGIN IMMEDIATE")
        db.execute("ROLLBACK")
        db.close()
    except Exception as e:
        bad.append({"db": p.split("/")[-1], "err": str(e)[:120]})
out = {"ts": time.strftime("%F %T"), "ok": not bad, "bad": bad}
with open("/home/j/.openclaw/workspace/state/work/db-write-probe.jsonl", "a") as f:
    f.write(json.dumps(out, ensure_ascii=False) + "\n")
print(json.dumps(out, ensure_ascii=False))
sys.exit(0 if not bad else 1)

