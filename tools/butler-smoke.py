#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""butler-smoke.py — 全管家真实冒烟（逐个发一句“自检：只回 OK”，看能否正常回话）

用途（主公 2026-12-16 19:45）：升级后 / 涉及管家权限变动时，一轮把所有管家都测了。
用法（默认 auto：近7天真调用过的管家 + 格格必测 + 随机3个，不含 main）:
  python3 tools/butler-smoke.py            # 智能选管家
  python3 tools/butler-smoke.py --all      # 全部管家（跳过 main）
  python3 tools/butler-smoke.py --only tax,fitness
  python3 tools/butler-smoke.py --include-main --random 0
  python3 tools/butler-smoke.py --limit 3
输出: state/regression/butler-smoke-latest.json + history.jsonl；rc=1 有 FAIL
"""
import argparse, datetime, json, os, random, shutil, subprocess, sys, time

W = "/home/j/.openclaw/workspace"
OUT = os.path.join(W, "state/regression")
os.makedirs(OUT, exist_ok=True)
PROMPT = "自检：直接回复 OK 两个字，不要调用任何工具，不要读写文件。"


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_agents():
    c = json.load(open("/home/j/.openclaw/openclaw.json"))
    return list((c.get("agents", {}).get("entries") or {}).keys())


def one(cli, aid, model, timeout, key):
    t0 = time.time()
    cmd = [cli, "agent", "--agent", aid, "--model", model, "--thinking", "off",
           "-m", PROMPT, "--json", "--session-key", key, "--timeout", str(timeout)]
    try:
        p = subprocess.run(cmd, cwd=W, capture_output=True, text=True, timeout=timeout + 25)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        rc = p.returncode
    except subprocess.TimeoutExpired:
        return {"id": aid, "ok": False, "sec": round(time.time() - t0, 1), "err": "timeout", "text": ""}
    txt = ""
    usage = {}
    try:
        # 输出可能前面有日志行；找第一个 { 到结尾的 JSON
        i = out.find("{")
        d = json.loads(out[i:]) if i >= 0 else {}
        st = d.get("status")
        pl = ((d.get("result") or {}).get("payloads") or [])
        txt = (pl[0].get("text") if pl else "") or ""
        meta = ((d.get("result") or {}).get("meta") or {}).get("agentMeta") or {}
        usage = meta.get("usage") or {}
        ok = (st == "ok") and bool(txt.strip())
        if not ok: rc = rc or 1
    except Exception as e:
        ok = False
        txt = "PARSE ERR %r %s" % (e, out[-160:])
    return {"id": aid, "ok": ok, "sec": round(time.time() - t0, 1), "rc": rc, "text": txt.strip()[:80],
            "in": usage.get("input"), "out": usage.get("output"), "cost": ((usage.get("cost") or {}).get("total"))}


def recent_active(cli, days=7):
    """近 N 天有真实调用的管家（会话 lastInteractionAt + 定时账本），排除本冒烟自己造的会话。"""
    ids = set()
    cut_ms = int((time.time() - days * 86400) * 1000)
    try:
        p = subprocess.run([cli, "sessions", "--all-agents", "--active", str(days * 24 * 60),
                            "--json", "--limit", "500"], cwd=W, capture_output=True, text=True, timeout=30)
        d = json.loads(p.stdout or "{}")
        for s in d.get("sessions") or []:
            k = s.get("key") or ""
            if "butler-smoke" in k:
                continue
            li = s.get("lastInteractionAt")
            if isinstance(li, (int, float)) and li >= cut_ms and k.startswith("agent:"):
                ids.add(k.split(":")[1])
    except Exception as e:
        print("WARN sessions recent_active:", e)
    try:
        import sqlite3, tempfile
        src = os.path.join(W, "state/ledger/jobs.db")
        tmp = tempfile.mktemp(suffix=".db")
        shutil.copyfile(src, tmp)
        db = sqlite3.connect(tmp)
        cut = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        for (aid,) in db.execute("select distinct agent from runs where started>=?", (cut,)):
            if aid: ids.add(aid)
        db.close(); os.unlink(tmp)
    except Exception as e:
        print("WARN jobs recent_active:", e)
    return ids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="deepseek/deepseek-flash")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--include-main", action="store_true")
    ap.add_argument("--all", action="store_true", help="测全部（默认只测近7天有调用的+格格+随机）")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--random", type=int, default=3, help="其他管家随机抽几个（默认3，0=不抽）")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--key", default="butler-smoke-" + datetime.datetime.now().strftime("%Y%m%d"))
    a = ap.parse_args()
    cli = shutil.which("openclaw") or "/home/j/.npm-global/bin/openclaw"
    allids = load_agents()
    pool = [x for x in allids if x != "main" or a.include_main]
    if a.only:
        ids = [x.strip() for x in a.only.split(",") if x.strip()]
    elif a.all:
        ids = list(pool)
    else:
        ra = recent_active(cli, a.days)
        chosen = [x for x in pool if x in ra]
        if "print" in pool and "print" not in chosen:
            chosen.append("print")
        rest = [x for x in pool if x not in chosen]
        if a.random > 0 and rest:
            rnd = random.Random(a.seed) if a.seed is not None else random.SystemRandom()
            chosen += rnd.sample(rest, min(a.random, len(rest)))
        ids = [x for x in pool if x in chosen]
        print("SELECT auto: 近%d天活跃=%d + 格格必测 + 随机%d => %d 个（%s）" % (a.days, len([x for x in pool if x in ra]), a.random, len(ids), ",".join(ids)), flush=True)
    if a.limit:
        ids = ids[:a.limit]
    rows = []
    total_in = total_out = 0
    total_cost = 0.0
    for i, aid in enumerate(ids, 1):
        r = one(cli, aid, a.model, a.timeout, a.key)
        rows.append(r)
        if isinstance(r.get("in"), int): total_in += r["in"]
        if isinstance(r.get("out"), int): total_out += r["out"]
        if isinstance(r.get("cost"), (int, float)): total_cost += r["cost"]
        print("%-2d %-4s %-18s %5ss in=%s out=%s %s" % (i, "PASS" if r["ok"] else "FAIL", aid, r["sec"], r.get("in"), r.get("out"), (r.get("text") or r.get("err") or "")[:40]), flush=True)
    bad = [r["id"] for r in rows if not r["ok"]]
    res = {"at": now(), "model": a.model, "total": len(rows), "pass": len(rows) - len(bad), "fail": len(bad),
           "failed": bad, "input_tokens": total_in, "output_tokens": total_out, "cost_usd": round(total_cost, 5),
           "rows": rows}
    json.dump(res, open(os.path.join(OUT, "butler-smoke-latest.json"), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "history.jsonl"), "a") as f:
        f.write(json.dumps(dict({"scope": "butlers-live"}, **{k: res[k] for k in ("at", "total", "pass", "fail", "failed", "input_tokens", "output_tokens", "cost_usd")}), ensure_ascii=False) + "\n")
    print("SUMMARY total=%d pass=%d fail=%d in=%d out=%d cost_usd=%.5f failed=%s" % (len(rows), len(rows) - len(bad), len(bad), total_in, total_out, total_cost, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
