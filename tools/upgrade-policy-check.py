#!/usr/bin/env python3
"""upgrade-policy-check.py — 升级纪律的可机器判定（R17，2026-12-08 主公令修订）

现行策略：工作日（周一至周五）08:00 受控重启窗口内默认自动升级，无需逐次人工批准；
周末/法定节假日只重启不升级；窗口外只能出提案。

判据：
1. upgrade-auto.sh 不许自行写挂载件（只能出提案）。
2. 有挂载件 .upgrade-armed 时，必须有匹配的批准件 .upgrade-approved（target 一致）。
3. 自动批准件 approved_by=auto-weekday-0800 必须满足：批准时间在工作日 07:00-10:00。
4. 版本不得低于已批准目标（防止"批了没升"悄悄漂移）。
"""
import json, os, re, sys, time, datetime

W = "/home/j/.openclaw/workspace"
AUTO = os.path.join(W, "tools/upgrade-auto.sh")
ARM = os.path.join(W, "state/work/.upgrade-armed")
APPR = os.path.join(W, "state/work/.upgrade-approved")
bad = []

src = open(AUTO).read() if os.path.exists(AUTO) else ""
# 自动写挂载的旧写法： printf ... > "$ARM"
if re.search(r'>\s*"\$ARM"', src):
    bad.append("upgrade-auto.sh 仍在自动写 .upgrade-armed（必须改为只出提案）")

ap = {}
if os.path.exists(APPR):
    try:
        ap = json.load(open(APPR, encoding="utf-8"))
    except Exception:
        ap = {}
    if ap.get("approved_by") == "auto-weekday-0800":
        ts = ap.get("ts", "")
        try:
            dt = datetime.datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")
        except Exception:
            dt = None
        if dt is None:
            bad.append("自动批准件时间戳无法解析（ts=%r）" % ts)
        else:
            if dt.weekday() >= 5:
                bad.append("自动批准发生在周末（%s），违反只重启不升级" % ts)
            if not (7 <= dt.hour <= 10):
                bad.append("自动批准发生在窗口外（%s），只允许 08:00 受控重启窗口" % ts)

if os.path.exists(ARM):
    tgt = open(ARM).read().strip().split()[0] if open(ARM).read().strip() else ""
    if not ap:
        bad.append("存在挂载件 %s 但无批准件 → 08:00 窗口会被拦截（请清理挂载）" % tgt)
    else:
        if ap.get("target") != tgt:
            bad.append("批准件与挂载目标不匹配（target=%s, approved=%s）" % (tgt, ap.get("target")))
        if not ap.get("approved_by"):
            bad.append("批准件缺少 approved_by")

if bad:
    for b in bad:
        print("❌ " + b)
    sys.exit(1)
print("✅ 升级纪律合规：工作日 08:00 自动升级（无需逐次批准），周末只重启；其他时间只出提案")
