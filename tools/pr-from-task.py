#!/usr/bin/env python3
"""pr-from-task.py — 派工单产出 → 提交/补丁/PR（ADE 第 2 件）
用法:
  pack <ticket> [--message m] [--dry-run]   在 worktree 里提交，生成补丁与 PR 描述
  push <ticket>                              推分支 + 开真 PR（需 token 与 repo.json）
  status <ticket>                            查 PR 与 CI 检查状态
  list                                       看 PR 队列
凭据: 环境变量 GH_TOKEN/GITHUB_TOKEN，或 ~/.openclaw/secrets-in/gh-token.txt (600)
仓库: state/pr-queue/repo.json {"repo":"owner/name","base":"main"}
"""
import json, os, shutil, subprocess, sys, time, urllib.request

REPO = "/home/j/.openclaw/workspace"
WT = "/home/j/.openclaw/worktrees"
Q = REPO + "/state/pr-queue"
STAGE = os.path.expanduser("~/.cache/oc-pr-stage")
TOKF = os.path.expanduser("~/.openclaw/secrets-in/gh-token.txt")

def sh(cmd, cwd=REPO, t=300):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_HTTP_VERSION="HTTP/1.1")
    r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=t, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")

def token():
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if t: return t.strip()
    try: return open(TOKF).read().strip()
    except Exception: return ""

def cfg():
    try: return json.load(open(Q + "/repo.json"))
    except Exception: return {}

def api(path, method="GET", body=None, tok=None):
    import urllib.error
    url = "https://api.github.com" + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "token " + (tok or token()))
    req.add_header("Accept", "application/vnd.github+json")
    if data: req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read().decode() or "{}")
        except Exception: return e.code, {}
    except Exception as e:
        return 0, {"message": str(e)}

def ticket(tid):
    try:
        import sqlite3
        c = sqlite3.connect("file:" + REPO + "/state/ledger/dispatch.db?mode=ro", uri=True)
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
        print("worktree 无改动"); return 1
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
            "- 验收命令: " + str(t.get("verify_cmd", "-")), "- 提交: " + sha, "", "## 改动", "", "```", st.strip()[:1500], "```", ""]
    open(d + "/PR.md", "w").write("\n".join(body))
    rec = {"ticket": tid, "sha": sha, "patch": d + "/" + sha + ".patch", "at": time.strftime("%F %T"), "status": "bundled"}
    open(Q + "/index.jsonl", "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("已打包", tid, sha, "->", d); return 0

def cmd_push(tid):
    tok = token()
    if not tok:
        print("缺 token: 放 ~/.openclaw/secrets-in/gh-token.txt (600) 或设 GH_TOKEN"); return 2
    c = cfg()
    repo = c.get("repo"); base = c.get("base", "main")
    if not repo:
        print("缺 state/pr-queue/repo.json，例：{\"repo\":\"owner/name\",\"base\":\"main\"}"); return 2
    d = Q + "/" + tid
    if not os.path.isdir(d):
        print("没有 bundle，先 pack " + tid); return 1
    if os.path.isdir(STAGE + "/.git"):
        sh("git remote set-url origin https://x-access-token:%s@github.com/%s.git" % (tok, repo), cwd=STAGE)
        sh("git fetch -q origin %s" % base, cwd=STAGE)
    else:
        shutil.rmtree(STAGE, ignore_errors=True)
        rc, out = sh("git clone -q --depth 1 https://x-access-token:%s@github.com/%s.git %s" % (tok, repo, STAGE))
        if rc != 0:
            print("clone 失败:", out[-200:]); return 1
    br = "task/" + tid
    sh("git checkout -q -B %s origin/%s" % (br, base), cwd=STAGE)
    dst = STAGE + "/tickets/" + tid
    os.makedirs(dst, exist_ok=True)
    for f in os.listdir(d):
        shutil.copy(os.path.join(d, f), dst)
    sh("git add -A && git -c user.name=guoguo -c user.email=guoguo@local commit -qm %s" % json.dumps("ticket " + tid), cwd=STAGE)
    rc, out = sh("git push -q -f origin %s" % br, cwd=STAGE)
    if rc != 0:
        print("push 失败:", out[-200:]); return 1
    body = ""
    try: body = open(d + "/PR.md").read()[:6000]
    except Exception: pass
    st, pr = api("/repos/%s/pulls" % repo, "POST", {"title": "ticket " + tid, "head": br, "base": base, "body": body}, tok)
    if st == 422 and "already exists" in str(pr):
        # 分支已有 PR：取回来复用（不重复开）
        owner = repo.split("/")[0]
        st2, lst = api("/repos/%s/pulls?state=all&head=%s:%s" % (repo, owner, br), "GET", None, tok)
        if st2 == 200 and lst:
            pr = lst[0]; st = 200
        else:
            print("PR 已存在但取不回来:", st2, str(lst)[:150]); return 1
    if st not in (200, 201):
        print("开 PR 失败:", st, str(pr)[:200]); return 1
    url = pr.get("html_url"); num = pr.get("number")
    print("PR 已开:", url)
    open(Q + "/index.jsonl", "a").write(json.dumps({"ticket": tid, "pr": url, "number": num, "repo": repo, "at": time.strftime("%F %T"), "status": "pr_open"}, ensure_ascii=False) + "\n")
    st2, chk = api("/repos/%s/commits/%s/check-runs" % (repo, pr.get("head", {}).get("sha", "")), "GET", None, tok)
    print("CI:", ("检查 %d 个" % chk.get("total_count", 0)) if st2 == 200 else ("未取到 (%d)" % st2))
    return 0

def cmd_status(tid):
    c = cfg(); repo = c.get("repo"); tok = token()
    if not (repo and tok):
        print("缺 repo.json 或 token"); return 2
    st, prs = api("/repos/%s/pulls?state=open&per_page=50" % repo, "GET", None, tok)
    if st != 200:
        print("查询失败", st); return 1
    hit = [p for p in prs if p.get("head", {}).get("ref") == "task/" + tid]
    if not hit:
        print("没有该工单的开放 PR"); return 1
    for p in hit:
        print(p["number"], p["html_url"], "mergeable=" + str(p.get("mergeable")))
    return 0

def cmd_list():
    p = Q + "/index.jsonl"
    if not os.path.exists(p):
        print("队列空"); return 0
    for line in open(p):
        if line.strip():
            r = json.loads(line)
            print("%-22s %-9s %s" % (r.get("ticket"), r.get("status"), r.get("pr") or r.get("sha", "")))
    return 0

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    c = sys.argv[1]
    if c == "pack" and len(sys.argv) > 2:
        m = None
        for i, a in enumerate(sys.argv):
            if a == "--message" and i + 1 < len(sys.argv): m = sys.argv[i + 1]
        return cmd_pack(sys.argv[2], m, "--dry-run" in sys.argv)
    if c == "push" and len(sys.argv) > 2:
        return cmd_push(sys.argv[2])
    if c == "status" and len(sys.argv) > 2:
        return cmd_status(sys.argv[2])
    if c == "list":
        return cmd_list()
    print(__doc__); return 2

if __name__ == "__main__":
    sys.exit(main())