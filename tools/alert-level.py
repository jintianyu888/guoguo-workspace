#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""alert-level.py — 告警分级（1-5 级，用 🚨 图标个数表示；2026-12-19 主公令）

标准：docs/告警分级-20261219.md
  1 级 🚨       提示/观察（可延后，进观察台账）
  2 级 🚨🚨     低优先（空闲/半价窗处理）
  3 级 🚨🚨🚨   异常（当天处理）
  4 级 🚨🚨🚨🚨 严重（立刻处理）
  5 级 🚨🚨🚨🚨🚨 最危险（立刻处理 + 先报主公）

用法：
  alert-level.py --auto "<文本>"          # 按文本自动判级，输出 1-5
  alert-level.py --prefix <1-5> "<文本>"   # 统一图标前缀后输出
  alert-level.py --selftest               # 自检（rc=0）
"""
import re
import sys

ICON = "🚨"
RUN = re.compile(r"^(" + ICON + r"\s*)+")

L5 = ("服务不可用", "数据丢失", "数据损坏", "泄密", "入侵", "被攻击", "全量备份丢失",
      "网关无法启动", "网关不可用", "磁盘 100%", "磁盘满 100%", "数据库损坏")
L4 = ("连续失败", "失败", "超时", "离线", "CRIT", "崩溃", "OOM", "不可用", "fatal",
      "error", "报错", "连不上", "掉线")
L3 = ("告警", "超阈值", "WARN", "异常", "卡住", "跟不上", "偏离")
L2 = ("状态", "漂移", "积压", "提醒", "待处理", "偏低", "偏高")


def classify(text):
    t = text or ""
    m = re.search(r"\[L([1-5])\]|L([1-5])｜|(?:等级|级别)\s*([1-5])", t)
    if m:
        return int(next(x for x in m.groups() if x))
    low = t.lower()
    for kw in L5:
        if kw.lower() in low:
            return 5
    for kw in L4:
        if kw.lower() in low:
            return 4
    for kw in L3:
        if kw.lower() in low:
            return 3
    for kw in L2:
        if kw.lower() in low:
            return 2
    return 1


def prefix(level, text):
    text = text or ""
    body = RUN.sub("", text).lstrip()
    if body.startswith("告警｜"):
        body = body
    return (ICON * max(1, min(5, int(level)))) + " " + body


def selftest():
    cases = [
        ("🚨🚨🚨🚨🚨 告警｜网关不可用", 5),
        ("🚨 告警｜备份任务失败 3 次", 4),
        ("📊 状态｜磁盘使用率偏高", 2),
        ("[L3] 某个异常", 3),
    ]
    for txt, want in cases:
        got = classify(txt)
        assert got == want, (txt, got, want)
    assert prefix(5, "🚨 告警｜测试") == "🚨🚨🚨🚨🚨 告警｜测试"
    assert prefix(2, "🚨🚨🚨🚨 告警｜测试") == "🚨🚨 告警｜测试"
    print("SELFTEST_OK")
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "--selftest":
        return selftest()
    if cmd == "--auto":
        print(classify(" ".join(argv[2:])))
        return 0
    if cmd == "--prefix" and len(argv) >= 4:
        lv = int(argv[2])
        print(prefix(lv, " ".join(argv[3:])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
