#!/usr/bin/env python3
"""worktree-task.py — 每个派工单一个隔离 git worktree（ADE 第 1 件）
用法:
  new <ticket> [--base main]     建 worktree + 分支 task/<ticket>
  list                           列出并对照工单状态
  rm <ticket> [--force]          清理（有未提交改动默认拒绝）
  gc [--apply]                   清掉已关闭工单的 worktree
约定: 全部落在 /home/j/.openclaw/worktrees/<ticket>，不碰主工作区
"""
import json, os, subprocess, sys, time

REPO = "/home/j/.openclaw/workspace"
ROOT = "/home/j/.openclaw/worktrees"
REG = REPO + "/state/work/worktrees.json"
DB = REPO + "/state/ledger/dispatch.db"

def sh(cmd, cwd=REPO, t=120):
    r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=t)
    return r.returncode, (r.stdout or "") + (r.stderr or "")

def reg():
    try:
        return json.load(open(REG))
    except Exception:
        return {}

def save(d):
    os.makedirs(os.path.dirname(REG), exist_ok=True)
    json.dump(d, open(REG, "w"), ensure_ascii=False, indent=1)

def ticket_status(tid):
    try:
        import sqlite3
        c = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
        row = c.execute("select status from jobs where id=?", (tid,)).fetchone()
        c.close()
        return row[0] if row else None
    except Exception:
        return None

def cmd_new(tid):
    os.makedirs(ROOT, exist_ok=True)
    path = ROOT + "/" + tid
    if os.path.exists(path):
        print("已存在:", path); return 1
    br = "task/" + tid
    rc, out = sh("git worktree add -b %s %s HEAD" % (br, path))
    print(("OK " if rc == 0 else "FAIL ") + out.strip()[:300])
    if rc == 0:
        d = reg(); d[tid] = {"path": path, "branch": br, "created": time.strftime("%F %T")}; save(d)
    return rc

def cmd_list():
    d = reg()
    if not d:
        print("无 worktree"); return 0
    for tid, v in d.items():
        print("%-22s %-8s %s" % (tid, ticket_status(tid) or "-", v["path"]))
    return 0

def cmd_rm(tid, force=False):
    d = reg()
    v = d.get(tid)
    if not v:
        print("未登记:", tid); return 1
    rc, out = sh("git -C %s status --porcelain" % v["path"])
    if out.strip() and not force:
        print("有未提交改动，拒绝删除（加 --force 强删）:\n" + out[:400]); return 1
    rc, out = sh("git worktree remove %s %s" % ("--force " if force else "", v["path"]))
    print(("OK " if rc == 0 else "FAIL ") + out.strip()[:300])
    if rc == 0:
        if not force:
            sh("git branch -D %s" % v["branch"])
        d.pop(tid, None); save(d)
    return rc

def cmd_gc(apply=False):
    d = reg(); gone = []
    for tid, v in list(d.items()):
        st = ticket_status(tid)
        if st in ("closed", "delivered", "verified"):
            gone.append(tid)
    if not gone:
        print("没有可清理的 worktree"); return 0
    print("可清理:", ", ".join(gone))
    if not apply:
        print("（预览；加 --apply 执行）"); return 0
    for tid in gone:
        cmd_rm(tid)
    return 0

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    c = sys.argv[1]
    if c == "new" and len(sys.argv) > 2:
        return cmd_new(sys.argv[2])
    if c == "list":
        return cmd_list()
    if c == "rm" and len(sys.argv) > 2:
        return cmd_rm(sys.argv[2], "--force" in sys.argv)
    if c == "gc":
        return cmd_gc("--apply" in sys.argv)
    print(__doc__); return 2

if __name__ == "__main__":
    sys.exit(main())