#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""review-gate.py v1.0 (2026-12-04) — 互审闸门：没有证据的意见不算意见

背景：旧互审（交换 markdown 意见）产出空壳、截断、落地 0 条。主公 2026-12-04 令：
"互审机制不好，找更好的办法"。

本工具把评审从「写作文」改成「提工单」，四道硬闸：
  1) 结构：必须是 JSON，字段齐全
  2) 证据：每条意见必须带 file:line 或 cmd: 实测输出，否则该条无效
  3) 杀伤：P0/P1 必须给 kill_test（一条能证伪它的命令）
  4) 落地：通过的意见才能 promote 成任务（带 verify），不落任务的意见自动丢弃

用法：
  review-gate.py check  <review.json> [--strict]
  review-gate.py promote <review.json> [--dry-run]
  review-gate.py stats [--days 7]

review.json 结构：
{
  "target": "被审对象（文件或任务名）",
  "reviewer": "maint|backup|model|work|hermess|main",
  "model": "zai/glm-5.4",
  "items": [
    {"id": "R1", "severity": "P0|P1|P2",
     "claim": "一句话结论",
     "evidence": "/path/file.py:123 或 cmd:grep -n xxx 输出",
     "impact": "会怎么死",
     "kill_test": "能证伪该结论的命令（P0/P1 必填）",
     "verify": "修完后用于验收的命令 或 HUMAN:<条件>",
     "suggest": "怎么改"}
  ]
}
"""
import json, os, re, subprocess, sys, datetime

WS = "/home/j/.openclaw/workspace"
LOG = os.path.join(WS, "state/work/review-gate.jsonl")
TASKS = os.path.join(WS, "state/tasks/tasks.json")
SEV = ("P0", "P1", "P2")
EV_FILE = re.compile(r"^[\w./\-~]+\.[A-Za-z0-9]{1,6}:\d+")
EV_CMD = re.compile(r"^cmd:.{6,}", re.S)


def die(msg, rc=2):
    print(msg)
    sys.exit(rc)


def load(fp):
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception as e:
        die("JSON 解析失败：%s" % e, 3)
    return d


def check_item(it, strict=False):
    errs = []
    for k in ("id", "severity", "claim", "evidence", "verify"):
        if not str(it.get(k, "")).strip():
            errs.append("缺字段 %s" % k)
    if it.get("severity") not in SEV:
        errs.append("severity 必须是 P0/P1/P2")
    ev = str(it.get("evidence", "")).strip()
    if ev and not (EV_FILE.match(ev) or EV_CMD.match(ev)):
        errs.append("证据不合格：需 file:line 或 cmd: 前缀（现在写的是『%s』）" % ev[:40])
    if it.get("severity") in ("P0", "P1") and not str(it.get("kill_test", "")).strip():
        errs.append("P0/P1 必须给 kill_test（能证伪的命令）")
    v = str(it.get("verify", "")).strip()
    if v and len(v) < 6:
        errs.append("verify 太短，写不出可执行口径")
    return errs


def cmd_check(args):
    fp = args[0]
    d = load(fp)
    items = d.get("items") or []
    if not items:
        die("❌ 无效评审：items 为空（空壳稿按 0 分记）", 1)
    good, bad = [], []
    for it in items:
        e = check_item(it)
        (bad if e else good).append((it, e))
    total = len(items)
    rate = len(bad) / total
    print("评审：%s ← %s（%s）" % (d.get("target"), d.get("reviewer"), d.get("model")))
    print("条数 %d｜通过 %d｜驳回 %d（%.0f%%）" % (total, len(good), len(bad), rate * 100))
    for it, e in bad:
        print("  ✗ %s %s" % (it.get("id"), "；".join(e)))
    verdict = "invalid" if rate > 0.3 else ("partial" if bad else "valid")
    print("判定：%s" % {"invalid": "无效评审（>30% 无证据）", "partial": "部分有效", "valid": "有效"}[verdict])
    rec = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "file": fp,
           "target": d.get("target"), "reviewer": d.get("reviewer"), "model": d.get("model"),
           "total": total, "good": len(good), "bad": len(bad), "verdict": verdict}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return 0 if verdict != "invalid" else 1


def next_no():
    try:
        d = json.load(open(TASKS, encoding="utf-8"))
        rows = d if isinstance(d, list) else (d.get("items") or d.get("tasks") or [])
        return max(int(r.get("no", 0)) for r in rows) + 1
    except Exception:
        return 10000


def cmd_promote(args):
    fp = args[0]
    dry = "--dry-run" in args
    d = load(fp)
    items = [it for it in (d.get("items") or []) if not check_item(it)]
    if not items:
        die("没有可转工单的条目（先跑 check）", 1)
    no = next_no()
    made = []
    for it in items:
        title = "[%s] %s（来自 %s 互审）" % (it["severity"], it["claim"][:60], d.get("reviewer"))
        verify = it["verify"]
        cmd = ["python3", "tools/tasks-db.py", "add", str(no), title,
               "prio=" + it["severity"], "kind=task", "verify=" + verify,
               "note=证据 %s｜影响 %s｜建议 %s" % (it.get("evidence", "")[:120], it.get("impact", "")[:120], it.get("suggest", "")[:160])]
        if dry:
            print("DRY #%d %s | verify=%s" % (no, title, verify))
        else:
            r = subprocess.run(cmd, cwd=WS, capture_output=True, text=True, timeout=60)
            print("  #%d %s" % (no, "OK" if r.returncode == 0 else "rc=%d %s" % (r.returncode, (r.stdout or r.stderr).strip()[:120])))
        made.append(no)
        no += 1
    print("共 %d 条%s" % (len(made), "（dry-run）" if dry else " 已入账"))
    return 0


def cmd_stats(args):
    if not os.path.exists(LOG):
        print("暂无记录")
        return 0
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]
    v = sum(1 for r in rows if r.get("verdict") == "valid")
    p = sum(1 for r in rows if r.get("verdict") == "partial")
    i = sum(1 for r in rows if r.get("verdict") == "invalid")
    print("累计评审 %d 次：有效 %d｜部分 %d｜无效 %d" % (len(rows), v, p, i))
    print("有效意见占比 %.0f%%（KPI 目标 ≥70%%）" % (100 * sum(r["good"] for r in rows) / max(1, sum(r["total"] for r in rows))))
    return 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 0
    c, a = sys.argv[1], sys.argv[2:]
    if c == "check":
        return cmd_check(a)
    if c == "promote":
        return cmd_promote(a)
    if c == "stats":
        return cmd_stats(a)
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
