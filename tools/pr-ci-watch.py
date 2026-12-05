#!/usr/bin/env python3
"""pr-ci-watch.py — 盯开放 PR 的 CI 状态，失败推飞书并记账（零 token）"""
import json, os, subprocess, sys, time, urllib.request, urllib.error
W = "/home/j/.openclaw/workspace"
TOKF = os.path.expanduser("~/.openclaw/secrets-in/gh-token.txt")
OUT = W + "/state/pr-queue/ci-last.json"

def tok():
    try: return open(TOKF).read().strip()
    except Exception: return ""

def api(path, t):
    r = urllib.request.Request("https://api.github.com" + path)
    r.add_header("Authorization", "token " + t)
    r.add_header("Accept", "application/vnd.github+json")
    for _ in range(3):
        try:
            with urllib.request.urlopen(r, timeout=30) as x: return json.loads(x.read().decode() or "{}")
        except Exception:
            time.sleep(3)
    return {}

def main():
    t = tok()
    if not t:
        print("no token"); return 0
    try: cfg = json.load(open(W + "/state/pr-queue/repo.json"))
    except Exception: print("no repo.json"); return 0
    repo = cfg.get("repo")
    prs = api("/repos/%s/pulls?state=open&per_page=50" % repo, t)
    rows = []
    fails = []
    for p in prs if isinstance(prs, list) else []:
        sha = (p.get("head") or {}).get("sha")
        chk = api("/repos/%s/commits/%s/check-runs" % (repo, sha), t)
        runs = chk.get("check_runs") or []
        bad = [r for r in runs if r.get("conclusion") in ("failure", "timed_out", "cancelled")]
        rows.append({"pr": p.get("number"), "branch": (p.get("head") or {}).get("ref"),
                     "checks": len(runs), "bad": len(bad), "url": p.get("html_url")})
        if bad:
            fails.append(rows[-1])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"at": time.strftime("%F %T"), "repo": repo, "prs": rows}, open(OUT, "w"), ensure_ascii=False, indent=1)
    print("PR %d 个，失败 %d 个" % (len(rows), len(fails)))
    if fails:
        msg = "PR CI 失败：" + "；".join("%s %s" % (f["pr"], f["url"]) for f in fails[:3])
        subprocess.run(["bash", W + "/tools/notify.sh", msg], timeout=60)
    return 0

if __name__ == "__main__":
    sys.exit(main())
