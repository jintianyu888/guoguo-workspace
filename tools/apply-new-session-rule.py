#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply-new-session-rule.py — 把「新会话提醒规则 v1」块幂等注入每个管家工作区的 AGENTS.md

真源：docs/新会话提醒规则-20261101.md
用法：
  python3 tools/apply-new-session-rule.py --dry-run   # 只看会改哪些
  python3 tools/apply-new-session-rule.py             # 实际注入（自动备份 .bak-YYYYMMDD）
"""
import json, os, shutil, subprocess, sys, tempfile
from datetime import datetime

BEGIN = "<!-- NEW-SESSION-RULE:v1 BEGIN"
END = "<!-- /NEW-SESSION-RULE:v1 -->"
MARK = "<!-- NEW-SESSION-RULE:v1"
MCOUNT = "NEW-SESSION-RULE:v1"

BLOCK = """<!-- NEW-SESSION-RULE:v1 BEGIN （自动注入，勿手改；真源 docs/新会话提醒规则-20261101.md） -->
## 新会话提醒（强制 · 主公 2026-11-01 令）
提醒前先跑 bash /home/j/.openclaw/workspace/tools/ctx-check.sh --agent <你的id>：rc=1 才允许提且必须带实测数字；rc=0 不许提；rc=2 报果果，不许猜。
提醒时机：14k 事件/14MB 告警或 20k/20MB 冻结；token ≥120k；长任务收尾/换话题/同事实 20 轮/连续 60 分钟/开重活前/察觉丢细节。
格式：一句话+续用建议 ≤3 行；先落盘任务 id/状态/下一步并给位置。
克制：同会话最多 3 次，间隔 ≥15 分钟且 ≥10 轮；主公说不用后不再提；刚 /new 前 5 轮不提；紧急排查/闲聊不提；无人值守不适用。
<!-- /NEW-SESSION-RULE:v1 -->
"""

def workspaces():
    try:
        out = subprocess.run(["openclaw", "agents", "list", "--json"], capture_output=True, text=True, timeout=120).stdout
        data = json.loads(out)
        ws = [a.get("workspace") for a in data if isinstance(a, dict) and a.get("workspace")]
    except Exception as e:
        print("WARN agents list 失败：%s" % e)
        ws = []
    extra = ["/home/j/.openclaw/workspace"]
    for p in extra + ws:
        pass
    seen, res = set(), []
    for p in (extra + ws):
        p = os.path.abspath(os.path.expanduser(p))
        if p in seen:
            continue
        seen.add(p)
        res.append(p)
    return res

def inject(path, dry):
    if not os.path.isfile(path):
        return "NOFILE"
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    if not src.strip():
        return "EMPTY-SKIP"
    if MARK in src:
        i = src.index(BEGIN) if BEGIN in src else src.index(MARK)
        j = src.index(END) + len(END)
        new = src[:i] + BLOCK.strip() + src[j:]
        action = "REPLACE"
    else:
        lines = src.split("\n")
        if lines and lines[0].startswith("#"):
            new = lines[0] + "\n\n" + BLOCK + "\n" + "\n".join(lines[1:])
        else:
            new = BLOCK + "\n" + src
        action = "INSERT"
    if dry:
        return action + "(dry)"
    if new == src:
        return "UNCHANGED"
    bak = path + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, bak)
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".agents-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    with open(path, "r", encoding="utf-8") as f:
        check = f.read()
    if len(check) < len(new) - 5 or check.count(MCOUNT) < 2 or check.count("<!-- /NEW-SESSION-RULE:v1 -->") < 1:
        shutil.copy2(bak, path)
        return "VERIFY-FAIL-ROLLBACK"
    return action

def main():
    dry = "--dry-run" in sys.argv
    rows = []
    for ws in workspaces():
        ap = os.path.join(ws, "AGENTS.md")
        rows.append((ws, inject(ap, dry)))
    ok = [r for r in rows if r[1] in ("INSERT", "REPLACE", "UNCHANGED", "INSERT(dry)", "REPLACE(dry)")]
    bad = [r for r in rows if r not in ok]
    for ws, st in rows:
        print("%-10s %s" % (st, ws))
    print("\n合计 %d 个工作区：可写 %d，跳过/异常 %d" % (len(rows), len(ok), len(bad)))
    return 0 if not bad else 1

if __name__ == "__main__":
    sys.exit(main())
