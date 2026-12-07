#!/usr/bin/env python3
"""upgrade-failure-log.py — 升级成功/失败结构化台账

用途：
  add     记录一次升级结果（成功/失败/回滚）
  report  输出历史失败模式，供下次预检复用
  check   机器校验：台账可解析、最新版本有记录、失败必须带原因与修复动作

真源：state/upgrade/upgrades.jsonl
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

P = "/home/j/.openclaw/workspace/state/upgrade/upgrades.jsonl"


def add(a):
    os.makedirs(os.path.dirname(P), exist_ok=True)
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "epoch": int(time.time()),
        "status": a.status,
        "from": a.from_,
        "to": a.to,
        "stage": a.stage,
        "reason": a.reason,
        "log": a.log,
        "fix": a.fix,
    }
    with open(P, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("OK", rec["ts"], rec["status"], rec["from"], "->", rec["to"])


def load():
    if not os.path.exists(P):
        return []
    out = []
    with open(P, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception as e:
                print(f"BAD line {i}: {e}", file=sys.stderr)
                raise SystemExit(2)
    return out


def report(days, brief):
    cutoff = time.time() - days * 86400
    recs = [r for r in load() if r.get("epoch", 0) >= cutoff]
    bad = [r for r in recs if r.get("status") != "ok"]
    print(f"近 {days} 天升级记录 {len(recs)} 条，失败/回滚 {len(bad)} 条")
    if not recs:
        print("（无记录）")
        return
    if not brief:
        for r in recs[-10:]:
            print(f"- {r.get('ts','')} {r.get('from','?')}->{r.get('to','?')} "
                  f"[{r.get('status','?')}/{r.get('stage','?')}] {r.get('reason','')}")
    if bad:
        print("历史失败模式（下次预检必须防）：")
        for r in bad[-5:]:
            print(f"- {r.get('from','?')}->{r.get('to','?')} [{r.get('stage','?')}] "
                  f"{r.get('reason','?')}｜防范：{r.get('fix') or '待补'}")


def current_version():
    try:
        out = subprocess.check_output(["openclaw", "--version"], text=True, timeout=20)
        m = re.search(r"\d{4}\.\d+\.\d+", out)
        return m.group(0) if m else ""
    except Exception:
        return ""


def check():
    recs = load()
    if not recs:
        print(f"红：{P} 不存在或为空，升级结果没有结构化台账")
        return 1
    cur = current_version()
    latest = recs[-1]
    # 成功：to=当前版本；回滚：from=当前版本。两者都算对得上。
    if cur and cur not in (latest.get("from"), latest.get("to")):
        print(f"红：当前版本 {cur}，但最新升级台账是 {latest.get('from')}->{latest.get('to')}")
        return 1
    now = time.time()
    problems = []
    for r in recs:
        if r.get("status") == "ok":
            continue
        age = now - r.get("epoch", 0)
        if not r.get("reason"):
            problems.append(f"{r.get('ts')} 失败无 reason")
        if not r.get("fix") and age > 86400:
            problems.append(f"{r.get('ts')} 失败超过 24h 未补 fix")
    if problems:
        print("红：" + "；".join(problems[:6]))
        return 1
    print(f"绿：升级台账 {len(recs)} 条，最新 {latest.get('from')}->{latest.get('to')}，失败均有原因/修复")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--status", required=True, choices=["ok", "fail", "rollback", "partial"])
    a.add_argument("--from", dest="from_", required=True)
    a.add_argument("--to", required=True)
    a.add_argument("--stage", default="")
    a.add_argument("--reason", default="")
    a.add_argument("--log", default="")
    a.add_argument("--fix", default="")
    r = sub.add_parser("report")
    r.add_argument("--days", type=int, default=30)
    r.add_argument("--brief", action="store_true")
    sub.add_parser("check")
    args = ap.parse_args()
    if args.cmd == "add":
        add(args)
        return 0
    if args.cmd == "report":
        report(args.days, args.brief)
        return 0
    if args.cmd == "check":
        return check()
    return 2


if __name__ == "__main__":
    sys.exit(main())
