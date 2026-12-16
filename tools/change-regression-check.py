#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""change-regression-check.py — 规则 R81：动过链条就必须有回归记录

判定：
1. 回归/冒烟脚本与升级挂接都在；
2. ~/.openclaw/openclaw.json 若在 30 分钟前被改过，则 state/regression/history.jsonl
   里必须有晚于该修改时间的回归记录（否则 FAIL，提示去跑 --scope all）。
"""
import datetime, json, os, sys

W = "/home/j/.openclaw/workspace"
CFG = os.path.expanduser("~/.openclaw/openclaw.json")
HIST = os.path.join(W, "state/regression/history.jsonl")
GRACE = 1800  # 改完 30 分钟内不判红，留出执行回归的窗口


def parse_at(s):
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.datetime.fromisoformat(s.replace("T", " "))


def main():
    fails = []
    for f in ("tools/post-upgrade-regression.py", "tools/butler-smoke.py"):
        if not os.path.exists(os.path.join(W, f)):
            fails.append("缺少 " + f)
    up = os.path.join(W, "tools/upgrade-openclaw.sh")
    if os.path.exists(up):
        txt = open(up, encoding="utf-8", errors="ignore").read()
        if "post-upgrade-regression.py" not in txt:
            fails.append("upgrade-openclaw.sh 未挂接 post-upgrade-regression.py")
    else:
        fails.append("缺少 tools/upgrade-openclaw.sh")
    newest = None
    if os.path.exists(HIST):
        for line in open(HIST, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                t = parse_at(d.get("at", ""))
                if newest is None or t > newest:
                    newest = t
            except Exception:
                continue
    if os.path.exists(CFG):
        cm = datetime.datetime.fromtimestamp(os.path.getmtime(CFG))
        age = (datetime.datetime.now() - cm).total_seconds()
        if age > GRACE:
            if newest is None or newest < cm:
                fails.append("openclaw.json 在 %s 改过，但之后没有回归记录（最新：%s）" % (cm.strftime("%m-%d %H:%M"), newest))
        else:
            print("SKIP 配置文件刚改 %ds 前（<30分钟窗口）" % int(age))
    if fails:
        for f in fails:
            print("FAIL " + f)
        print("FIX：python3 tools/post-upgrade-regression.py --scope all")
        return 1
    print("PASS 链条变更回归：脚本/挂接齐全；配置改动后有回归记录（最新 %s）" % (newest or "无"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
