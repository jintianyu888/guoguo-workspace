#!/usr/bin/env python3
"""pr-from-task.py — 派工单产出 → 提交/补丁/PR（ADE 第 2 件）
用法:
  pack <ticket> [--message m] [--dry-run]   在 worktree 里提交，生成补丁与 PR 描述
  list                                       看 PR 队列
  push <ticket>                              有 GH_TOKEN 时推分支并开 PR；否则报缺凭据
行为:
  - 无 GH_TOKEN/GITHUB_TOKEN 时只产 bundle（补丁+PR 正文+CI 清单），不联网
  - 产物落 state/pr-queue/<ticket>/，索引 state/pr-queue/index.jsonl
"""
import json, os, subprocess, sys, time

REPO = "/home/j/.openclaw/workspace"
WT = "/home/j/.openclaw/worktrees"
Q = REPO + "/state/pr-queue"
DB = REPO + "/state/ledger/dispatch.db"

def sh(cmd, cwd=REPO, t=180):
    r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=t)
    return r.returncode, (r.stdout or "") + (r.stderr or "")

def ticket(tid):
    try:
        import sqlite3
        c = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        row = c.execute("select * from jobs where id=?", (tid,)).fetchone()
        c.close()
        return dict(row) if row else {}
    except Exception:
        return {}

def cmd_pack(tid, msg=None, dry=False):
    path = WT + "/" + tid
    if not os.path.isdir(path):
        print("没有该 worktree，先跑 tools/worktree-task.py new " + tid); return 1
    t = ticket(tid)
    msg = msg or ("task %s: %s" % (tid, t.get("title", "")[:60]))
    rc, st = sh("git status --porcelain", cwd=path)
    if not st.strip():
        print("worktree 无改动，无需提交"); return 1
    if dry:
        print("[dry] 将提交:\n" + st[:800]); return 0
    rc, out = sh("git add -A && git -c user.name=guoguo -c user.email=guoguo@local commit -m %s" % json.dumps(msg), cwd=path)
    if rc != 0:
        print("提交失败:", out[-300:]); return 1
    rc, sha = sh("git rev-parse --short HEAD", cwd=path)
    sha = sha.strip()
    d = Q + "/" + tid
    os.makedirs(d, exist_ok=True)
    sh("git format-patch -1 --stdout HEAD > %s/%s.patch" % (d, sha), cwd=path)
    body = ["# PR: " + (t.get("title") or tid), "", "- 工单: " + tid, "- 负责人: " + str(t.get("owner", "-")),
            "- 验收命令: " + str(t.get("verify", "-")), "- 提交: " + sha, "", "## 改动", "", "```", st.strip()[:1500], "```", ""]
    open(d + "/PR.md", "w").write("\n".join(body))
    rec = {"ticket": tid, "sha": sha, "patch": d + "/" + sha + ".patch", "at": time.strftime("%F %T"), "status": "bundled"}
    open(Q + "/index.jsonl", "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("已打包", tid, sha, "->", d)
    return 0

def cmd_list():
    p = Q + "/index.jsonl"
    if not os.path.exists(p):
        print("队列空"); return 0
    for line in open(p):
        if line.strip():
            r = json.loads(line)
            print("%-22s %-9s %s %s" % (r["ticket"], r.get("status"), r["sha"], r["at"]))
    return 0

def cmd_push(tid):
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not tok:
        print("缺 GH_TOKEN：本地只有 bundle。要开真 PR，需给我一个有 repo 写权限的 token（走 secrets，不入聊天）。")
        return 2
    print("有凭据，但远端仓库尚未配置 GitHub remote；先定 repo（owner/name）再执行。")
    return 2

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    c = sys.argv[1]
    if c == "pack" and len(sys.argv) > 2:
        m = None
        for i, a in enumerate(sys.argv):
            if a == "--message" and i + 1 < len(sys.argv):
                m = sys.argv[i + 1]
        return cmd_pack(sys.argv[2], m, "--dry-run" in sys.argv)
    if c == "list":
        return cmd_list()
    if c == "push" and len(sys.argv) > 2:
        return cmd_push(sys.argv[2])
    print(__doc__); return 2

if __name__ == "__main__":
    sys.exit(main())