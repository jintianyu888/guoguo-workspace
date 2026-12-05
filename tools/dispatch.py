#!/usr/bin/env python3
"""dispatch.py — 派工单（总管 -> 管家）v0.1
主公 2026-12-05 令：所有任务交给我，我分配给管家并监督执行与验收。
真源：state/ledger/dispatch.db（只准经本工具读写）
用法:
  python3 tools/dispatch.py new "标题" --owner maint --brief "要求" --deliverable "交付物" --verify "验证命令" [--due 2026-12-06T12:00]
  python3 tools/dispatch.py list [--owner X] [--open]
  python3 tools/dispatch.py show <id>
  python3 tools/dispatch.py accept <id> [--note 说明]
  python3 tools/dispatch.py deliver <id> --evidence "命令/文件"
  python3 tools/dispatch.py verify <id>            # 跑 verify_cmd，rc=0 自动关单
  python3 tools/dispatch.py reject <id> --why "原因"  # 退回重做（attempts+1）
  python3 tools/dispatch.py close <id> --note "人工关单"
  python3 tools/dispatch.py overdue                 # SLA 超期清单（升级用）
  python3 tools/dispatch.py stats [--days 30]
"""
import argparse, json, os, sqlite3, subprocess, sys, time, datetime

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(WS, "state", "ledger", "dispatch.db")
os.makedirs(os.path.dirname(DB), exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY,
  created TEXT NOT NULL,
  title TEXT NOT NULL,
  brief TEXT,
  owner TEXT NOT NULL,
  deliverable TEXT,
  verify_cmd TEXT,
  due TEXT,
  status TEXT NOT NULL DEFAULT 'assigned',
  accepted_at TEXT, delivered_at TEXT, closed_at TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  evidence TEXT, verify_rc INTEGER, verify_out TEXT,
  score INTEGER, note TEXT
);"""

def conn():
    c = sqlite3.connect(DB, timeout=10)
    c.execute(SCHEMA); c.commit()
    return c

def now():
    return datetime.datetime.now().isoformat(timespec="seconds")

def new_id():
    return "D" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

def cmd_new(a):
    c = conn(); i = new_id()
    c.execute("INSERT INTO jobs(id,created,title,brief,owner,deliverable,verify_cmd,due) VALUES(?,?,?,?,?,?,?,?)",
              (i, now(), a.title, a.brief, a.owner, a.deliverable, a.verify, a.due))
    c.commit()
    # 落 inbox（agent-msg 是唯一保证可达的渠道）
    msg = f"【派工 {i}】{a.title}\n要求：{a.brief or '-'}\n交付物：{a.deliverable or '-'}\n验收：{a.verify or '-'}\n期限：{a.due or '-'}\n受理：python3 tools/dispatch.py accept {i}"
    rc = subprocess.run(["bash", os.path.join(WS, "tools", "agent-msg.sh"), "send", a.owner, msg],
                        capture_output=True, text=True, timeout=30)
    print(f"NEW {i} -> {a.owner}  inbox_rc={rc.returncode}")
    if rc.returncode != 0:
        print("WARN inbox 投递失败：", (rc.stderr or rc.stdout)[:200])
    return i

def rows(c, sql, args=()):
    cur = c.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]

def fmt(rs):
    for r in rs:
        due = r.get("due") or "-"
        print(f"{r['id']}  {r['status']:<9} {r['owner']:<12} {r['title'][:40]:<42} due={due} try={r['attempts']}")
    if not rs: print("（无）")

def cmd_list(a):
    c = conn()
    sql = "SELECT * FROM jobs"; w = []; args = []
    if a.owner: w.append("owner=?"); args.append(a.owner)
    if a.open: w.append("status NOT IN ('verified','closed')")
    if w: sql += " WHERE " + " AND ".join(w)
    sql += " ORDER BY created DESC LIMIT 50"
    fmt(rows(c, sql, args))

def cmd_show(a):
    c = conn(); r = rows(c, "SELECT * FROM jobs WHERE id=?", (a.id,))
    if not r: print("没有这个单"); return
    for k, v in r[0].items():
        if v not in (None, ""): print(f"{k}: {v}")

def setstatus(a, st, extra=None):
    c = conn(); r = rows(c, "SELECT * FROM jobs WHERE id=?", (a.id,))
    if not r: print("没有这个单"); return False
    sets = ["status=?"]; args = [st]
    for k, v in (extra or {}).items():
        sets.append(f"{k}=?"); args.append(v)
    args.append(a.id)
    c.execute("UPDATE jobs SET " + ",".join(sets) + " WHERE id=?", args); c.commit()
    print(f"{a.id} -> {st}")
    return True

def cmd_accept(a):
    setstatus(a, "in_progress", {"accepted_at": now()})
    # ADE: 可选给工单建隔离 worktree（--worktree）
    if getattr(a, "worktree", False):
        import subprocess
        r = subprocess.run(["python3", "/home/j/.openclaw/workspace/tools/worktree-task.py", "new", a.id],
                           capture_output=True, text=True, timeout=300)
        print((r.stdout or "").strip()[-300:])

def cmd_deliver(a):
    setstatus(a, "delivered", {"delivered_at": now(), "evidence": a.evidence})
    # ADE 接线（2026-12-05）：有 worktree 且有 PR 仓库配置时，自动 pack + push 开 PR
    import os, subprocess
    W = "/home/j/.openclaw/workspace"
    wt = "/home/j/.openclaw/worktrees/" + a.id
    if os.path.isdir(wt) and os.path.exists(W + "/state/pr-queue/repo.json"):
        for step in (["pack", a.id], ["push", a.id]):
            r = subprocess.run(["python3", W + "/tools/pr-from-task.py"] + step,
                               capture_output=True, text=True, timeout=300)
            print((r.stdout or "").strip()[-300:])

def cmd_verify(a):
    c = conn(); r = rows(c, "SELECT * FROM jobs WHERE id=?", (a.id,))
    if not r: print("没有这个单"); return
    j = r[0]; vc = j.get("verify_cmd")
    if not vc:
        print("该单没有 verify_cmd，不能机器验收"); return
    t0 = time.time()
    try:
        p = subprocess.run(["bash", "-lc", vc], cwd=WS, capture_output=True, text=True, timeout=300)
        rc, out = p.returncode, (p.stdout + p.stderr)[-2000:]
    except subprocess.TimeoutExpired:
        rc, out = 124, "verify 超时(300s)"
    st = "verified" if rc == 0 else "rejected"
    c.execute("UPDATE jobs SET status=?,verify_rc=?,verify_out=?,closed_at=? WHERE id=?",
              (st, rc, out, now() if rc == 0 else None, a.id)); c.commit()
    print(f"{a.id} verify rc={rc} ({time.time()-t0:.1f}s) -> {st}")
    print(out[-500:] if out else "")

def cmd_reject(a):
    c = conn(); r = rows(c, "SELECT * FROM jobs WHERE id=?", (a.id,))
    if not r: return
    n = (r[0]["attempts"] or 0) + 1
    st = "escalated" if n >= 3 else "assigned"
    c.execute("UPDATE jobs SET status=?,attempts=?,note=? WHERE id=?", (st, n, a.why, a.id)); c.commit()
    print(f"{a.id} 退回（第{n}次）-> {st}")
    subprocess.run(["bash", os.path.join(WS, "tools", "agent-msg.sh"), "send", r[0]["owner"],
                    f"【退回 {a.id}】{a.title}\n原因：{a.why}\n请重做，交付后 python3 tools/dispatch.py deliver {a.id} --evidence ..."],
                   capture_output=True, text=True, timeout=30)

def cmd_close(a):
    setstatus(a, "closed", {"closed_at": now(), "note": a.note})

def cmd_overdue(a):
    c = conn()
    rs = rows(c, "SELECT * FROM jobs WHERE status NOT IN ('verified','closed') AND due IS NOT NULL AND due < ? ORDER BY due", (now(),))
    fmt(rs)

def cmd_stats(a):
    c = conn(); since = (datetime.datetime.now() - datetime.timedelta(days=a.days)).isoformat(timespec="seconds")
    rs = rows(c, "SELECT status,COUNT(*) n FROM jobs WHERE created>=? GROUP BY status", (since,))
    print(f"近 {a.days} 天：", {r["status"]: r["n"] for r in rs} or "无记录")
    rs2 = rows(c, "SELECT owner,COUNT(*) n,SUM(CASE WHEN status IN ('verified','closed') THEN 1 ELSE 0 END) ok FROM jobs WHERE created>=? GROUP BY owner ORDER BY n DESC", (since,))
    for r in rs2:
        rate = (r["ok"] or 0) / r["n"] * 100
        print(f"  {r['owner']:<12} {r['n']:>3} 单  收口率 {rate:.0f}%")

def main():
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    n = sp.add_parser("new"); n.add_argument("title"); n.add_argument("--owner", required=True)
    n.add_argument("--brief"); n.add_argument("--deliverable", dest="deliverable"); n.add_argument("--verify"); n.add_argument("--due")
    n.set_defaults(f=cmd_new)
    l = sp.add_parser("list"); l.add_argument("--owner"); l.add_argument("--open", action="store_true"); l.set_defaults(f=cmd_list)
    s = sp.add_parser("show"); s.add_argument("id"); s.set_defaults(f=cmd_show)
    ac = sp.add_parser("accept"); ac.add_argument("id"); ac.add_argument("--worktree", action="store_true"); ac.set_defaults(f=cmd_accept)
    d = sp.add_parser("deliver"); d.add_argument("id"); d.add_argument("--evidence", required=True); d.set_defaults(f=cmd_deliver)
    v = sp.add_parser("verify"); v.add_argument("id"); v.set_defaults(f=cmd_verify)
    rj = sp.add_parser("reject"); rj.add_argument("id"); rj.add_argument("--why", required=True); rj.set_defaults(f=cmd_reject)
    cl = sp.add_parser("close"); cl.add_argument("id"); cl.add_argument("--note", required=True); cl.set_defaults(f=cmd_close)
    ov = sp.add_parser("overdue"); ov.set_defaults(f=cmd_overdue)
    st = sp.add_parser("stats"); st.add_argument("--days", type=int, default=30); st.set_defaults(f=cmd_stats)
    a = ap.parse_args(); a.f(a)

if __name__ == "__main__":
    main()
