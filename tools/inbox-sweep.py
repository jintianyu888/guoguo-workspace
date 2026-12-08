#!/usr/bin/env python3
"""inbox-sweep.py — 收件箱清扫（2026-12-08 周审立）

问题：轮换脚本每晚往每个管家 inbox 塞一条「上下文已轮换」，谁也回执不了；
真实消息又常年不 ack，导致「未读」指标全是死信，真问题被埋。

做法：不删任何东西，只把已失效的消息移进 inbox/.done/：
  - 自动通知（正文含【上下文已轮换】/【自轮换接续】，或文件名以 _ 开头）→ .done/auto/
  - 真实消息超过 --age 天（默认 14）→ .done/aged-YYYYMMDD/
保留近 14 天的真实消息原样待读。每次运行追加 state/work/inbox-sweep.jsonl。

用法：python3 tools/inbox-sweep.py [--apply] [--age 14] [--all] [--quiet]
默认 dry-run，只打印不移动。
"""
import json, os, re, sys, time

W = "/home/j/.openclaw/workspace"
LOG = W + "/state/work/inbox-sweep.jsonl"
AGENTS = ["calendar","class-schedule","cooking","doll-brand","fitness","health-doudou",
          "health-self","health-wife","mom-health","news","piano-app","piano-room","print",
          "schedule-doudou","script-mystery","sheet-music","study","tax","wealth"]
AUTO_MARKS = ("【上下文已轮换】", "【自轮换接续】")

def workspaces(agent):
    for p in ("/home/j/openclaw-workspaces/" + agent,
              "/home/j/.openclaw/workspace-" + agent):
        if os.path.isdir(p):
            yield p

def msg_date(fn, path):
    m = re.match(r"(\d{8})", fn)
    if m:
        try:
            return time.mktime(time.strptime(m.group(1), "%Y%m%d"))
        except ValueError:
            pass
    return os.path.getmtime(path)

def main():
    apply = "--apply" in sys.argv
    quiet = "--quiet" in sys.argv
    age = 14
    for i, a in enumerate(sys.argv):
        if a == "--age" and i + 1 < len(sys.argv):
            age = int(sys.argv[i + 1])
    agents = AGENTS
    if "--all" in sys.argv:
        base = "/home/j/openclaw-workspaces"
        agents = sorted([d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)) and not d.startswith(".")])
    cutoff = time.time() - age * 86400
    now = time.strftime("%Y%m%d")
    rows, tot_auto, tot_aged, tot_keep = [], 0, 0, 0
    for ag in agents:
        n_auto = n_aged = n_keep = 0
        for ws in workspaces(ag):
            inbox = ws + "/inbox"
            if not os.path.isdir(inbox):
                continue
            for fn in sorted(os.listdir(inbox)):
                if not fn.endswith(".md"):
                    continue
                path = inbox + "/" + fn
                try:
                    body = open(path, encoding="utf-8", errors="ignore").read(400)
                except OSError:
                    continue
                auto = fn.startswith("_") or any(k in body for k in AUTO_MARKS)
                if auto:
                    dest, bucket = inbox + "/.done/auto", "auto"
                elif msg_date(fn, path) < cutoff:
                    dest, bucket = inbox + "/.done/aged-" + now, "aged"
                else:
                    n_keep += 1
                    continue
                if apply:
                    os.makedirs(dest, exist_ok=True)
                    os.replace(path, dest + "/" + fn)
                if bucket == "auto":
                    n_auto += 1
                else:
                    n_aged += 1
        tot_auto += n_auto; tot_aged += n_aged; tot_keep += n_keep
        rows.append({"agent": ag, "auto": n_auto, "aged": n_aged, "keep": n_keep})
    mode = "apply" if apply else "dry"
    summary = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "mode": mode, "age_days": age,
               "auto": tot_auto, "aged": tot_aged, "keep": tot_keep, "agents": rows}
    if apply:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    if not quiet:
        print(("[已执行]" if apply else "[dry-run]") + " 归档自动通知 %d 条，归档超 %d 天旧消息 %d 条，保留待读 %d 条" % (tot_auto, age, tot_aged, tot_keep))
        for r in rows:
            if r["auto"] or r["aged"]:
                print("  %-16s auto=%-3d aged=%-3d keep=%d" % (r["agent"], r["auto"], r["aged"], r["keep"]))
    return 0

if __name__ == "__main__":
    sys.exit(main())
