#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chain-review.py — 链条清单 + 定期送模型做优化审查

用法:
  python3 tools/chain-review.py inventory          # 生成全部任务链条清单
  python3 tools/chain-review.py show <关键词>       # 看某条链的包
  python3 tools/chain-review.py review <关键词> [--advisor qwen4|glm] [--dry]
  python3 tools/chain-review.py next [--advisor qwen4|glm] [--dry]   # 轮审下一条（游标推进）

产出: state/work/chain-review/inventory.{json,md}；packets/；history.jsonl；cursor.txt
"""
import argparse, datetime, json, os, re, shutil, sqlite3, subprocess, sys, tempfile

W = "/home/j/.openclaw/workspace"
OUT = os.path.join(W, "state/work/chain-review")
os.makedirs(os.path.join(OUT, "packets"), exist_ok=True)
SCRIPT_RE = re.compile(r"(?:/home/j/[^\s\"'<>|;]+?\.(?:sh|py|js)|tools/[\w./-]+\.(?:sh|py|js))")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_jobs():
    p = subprocess.run(["openclaw", "cron", "list", "--json"], cwd=W, capture_output=True, text=True, timeout=60)
    d = json.loads(p.stdout or "{}")
    return d.get("jobs", [])


def sched_str(s):
    s = s or {}
    if s.get("expr"):
        return s["expr"] + (" %s" % s.get("tz", "")) if s.get("tz") else s["expr"]
    if s.get("at"):
        return "at " + str(s["at"])[:16]
    if s.get("everyMs"):
        return "every %ss" % int(s["everyMs"] / 1000)
    return str(s)[:40]


def scripts_of(text):
    text = text or ""
    dirs = re.findall(r"cd\s+(/[^\s;&|'\"`]+)", text)
    out = []
    for m in SCRIPT_RE.findall(text):
        cands = [m] if m.startswith("/") else ([os.path.join(d, m) for d in dirs] + [os.path.join(W, m)])
        p = next((c for c in cands if os.path.isfile(c)), cands[-1])
        if p not in out:
            out.append(p)
    return out


def disp(p):
    return p.replace(W + "/", "")


def build_inventory():
    jobs = get_jobs()
    rows = []
    for j in jobs:
        p = j.get("payload") or {}
        kind = p.get("kind")
        if kind == "command":
            text = " ".join(p.get("argv") or [])
        else:
            text = p.get("message") or ""
        rows.append({
            "id": j.get("id"), "name": j.get("name") or "(no name)",
            "agent": j.get("agentId") or (j.get("owner") or {}).get("agentId") or "-",
            "schedule": sched_str(j.get("schedule")), "kind": kind,
            "enabled": bool(j.get("enabled", True)),
            "scripts": scripts_of(text), "text": text,
            "last": (j.get("state") or {}).get("lastRunStatus"),
            "last_ms": (j.get("state") or {}).get("lastRunAtMs"),
            "timeout": p.get("timeoutSeconds"),
        })
    rows.sort(key=lambda r: (r["name"] or ""))
    json.dump({"at": now(), "count": len(rows), "jobs": rows},
              open(os.path.join(OUT, "inventory.json"), "w"), ensure_ascii=False, indent=1)
    lines = ["# 任务链条清单 · %s（共 %d 条）" % (now(), len(rows)), ""]
    for r in rows:
        lines.append("- %s｜%s｜%s｜%s｜脚本=%s｜上次=%s" % (
            r["name"], r["agent"], r["schedule"], r["kind"],
            ",".join(disp(x) for x in r["scripts"]) or "-", r["last"] or "-"))
    open(os.path.join(OUT, "inventory.md"), "w").write("\n".join(lines) + "\n")
    print("inventory: %d chains -> %s/inventory.{json,md}" % (len(rows), OUT))
    return rows


def run_stats(job_id):
    try:
        tmp = tempfile.mktemp(suffix=".db")
        shutil.copyfile(os.path.join(W, "state/ledger/jobs.db"), tmp)
        db = sqlite3.connect(tmp)
        cut = (datetime.datetime.now() - datetime.timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        r = db.execute("select count(*), sum(case when lower(status) not in ('ok','success','done') then 1 else 0 end), avg(seconds), max(started) from runs where job_id=? and started>=?", (job_id, cut)).fetchone()
        db.close(); os.unlink(tmp)
        return {"n": r[0] or 0, "fail": int(r[1] or 0), "avg_s": round(r[2], 1) if r[2] else None, "last": r[3]}
    except Exception as e:
        return {"err": str(e)}


def find_one(rows, kw):
    hits = [r for r in rows if kw and (kw in r["name"] or kw == r["id"] or kw in (r["id"] or ""))]
    if not hits:
        sys.exit("没找到链条: %s" % kw)
    return hits[0]


def make_packet(r):
    buf = []
    buf.append("# 链条审查：%s" % r["name"])
    buf.append("")
    buf.append("- 任务ID：%s" % r["id"])
    buf.append("- 管家：%s｜调度：%s｜类型：%s" % (r["agent"], r["schedule"], r["kind"]))
    buf.append("- 上次状态：%s｜最近30天统计：%s" % (r["last"], json.dumps(run_stats(r["id"]), ensure_ascii=False)))
    buf.append("")
    buf.append("## 当前命令/提示词")
    buf.append("    " + (r["text"] or "").replace("\n", "\n    ")[:6000])
    buf.append("")
    buf.append("## 引用的脚本")
    total = 0
    queue = list(r["scripts"]); seen = set(); depth = {s: 0 for s in queue}
    while queue and total < 14000:
        s = queue.pop(0)
        if s in seen: continue
        seen.add(s)
        p = s if os.path.isabs(s) else os.path.join(W, s)
        if not os.path.isfile(p):
            buf.append("- %s（找不到文件）" % disp(s)); continue
        try:
            body = open(p, encoding="utf-8", errors="ignore").read()
        except Exception as e:
            buf.append("- %s（读取失败 %s）" % (s, e)); continue
        if depth.get(s, 0) < 2:
            for nxt in scripts_of(body):
                if nxt not in seen and nxt not in queue and len(seen) + len(queue) < 15:
                    queue.append(nxt); depth[nxt] = depth.get(s, 0) + 1
        cap = min(6000, max(0, 14000 - total))
        if cap <= 0:
            buf.append("- %s（省略，已超 14000 字符）" % s); continue
        piece = body[:cap]; total += len(piece)
        buf.append("### %s（%d 字节）" % (disp(s), os.path.getsize(p)))
        buf.append("```bash\n" + piece + "\n```")
    buf.append("")
    buf.append("## 审查要求")
    buf.append("这是 /home/j/.openclaw/workspace 里的一条自动化任务链条。请审查：")
    buf.append("1) 有没有更简单/更稳/更省的做法（具体到脚本/命令/调度）")
    buf.append("2) 漏项、边界、失败处理、可观测性风险")
    buf.append("3) 按 收益/成本/风险 排出可落地改造建议，给验证命令；不要泛泛而谈")
    return "\n".join(buf)


def load_rows():
    p = os.path.join(OUT, "inventory.json")
    if os.path.exists(p):
        try:
            d = json.load(open(p))
            if d.get("jobs"):
                return d["jobs"]
        except Exception:
            pass
    return build_inventory()


def do_review(r, advisor, dry):
    pkt = make_packet(r)
    slug = re.sub(r"[^\w-]+", "_", r["name"])[:40]
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    pp = os.path.join(OUT, "packets", "%s-%s.md" % (ts, slug))
    open(pp, "w").write(pkt)
    print("packet:", pp, len(pkt), "chars")
    rec = {"at": now(), "name": r["name"], "id": r["id"], "packet": pp, "advisor": advisor}
    if dry:
        print(pkt[:1500])
    else:
        goal = "审查这条自动化任务链条：找更优方法/漏项/风险，给可落地改造建议"
        p = subprocess.run(["python3", os.path.join(W, "tools/advice-ask.py"), "--plan", pp,
                            "--advisor", advisor, "--goal", goal, "--max-chars", "16000"],
                           cwd=W, capture_output=True, text=True, timeout=300)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        print(out[-2000:])
        rec["rc"] = p.returncode
        m = re.search(r"state/advice/[\w./-]+", out)
        if m: rec["advice"] = m.group(0)
    with open(os.path.join(OUT, "history.jsonl"), "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["inventory", "show", "review", "next"])
    ap.add_argument("kw", nargs="?", default="")
    ap.add_argument("--advisor", default="qwen4")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.cmd == "inventory":
        build_inventory(); return
    rows = load_rows()
    if a.cmd in ("show", "review"):
        r = find_one(rows, a.kw)
        if a.cmd == "show":
            print(make_packet(r)); return
        do_review(r, a.advisor, a.dry); return
    if a.cmd == "next":
        cur = 0
        cp = os.path.join(OUT, "cursor.txt")
        if os.path.exists(cp):
            try: cur = int(open(cp).read().strip())
            except Exception: cur = 0
        r = rows[cur % len(rows)]
        open(cp, "w").write(str((cur + 1) % len(rows)))
        do_review(r, a.advisor, a.dry)


if __name__ == "__main__":
    main()
