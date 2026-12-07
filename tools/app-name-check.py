#!/usr/bin/env python3
# app-name-check.py — 自建 App/软件名必须是正好两个汉字（R64）
import json, re, sys, os
WS = "/home/j/.openclaw/workspace"
REG = os.path.join(WS, "state/apps/names.json")
bad = []
names = []
if os.path.exists(REG):
    d = json.load(open(REG, encoding="utf-8"))
    for a in d.get("apps", []):
        n = (a.get("name") or "").strip()
        names.append(n)
        if not re.fullmatch(r"[\u4e00-\u9fff]{2}", n):
            bad.append(f"{a.get('id','?')}: {n!r} 不是两个汉字")
else:
    bad.append(f"缺 {REG}")
# 桌面控制台版本清单
v = os.path.join(WS, "state/desktop-console/version.json")
if os.path.exists(v):
    n = (json.load(open(v, encoding="utf-8")).get("name") or "").strip()
    if not re.fullmatch(r"[\u4e00-\u9fff]{2}", n):
        bad.append(f"desktop-console: {n!r} 不是两个汉字")
if len(names) != len(set(names)):
    bad.append("重名：" + ",".join(n for n in set(names) if names.count(n) > 1))
if bad:
    print("红：软件命名不合格")
    for b in bad:
        print(" -", b)
    sys.exit(1)
print("绿：软件命名均为两个汉字：" + "、".join(names))
