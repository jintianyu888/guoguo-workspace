#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capability-trend.py — 管家能力评分台账 + 成长对比（零 token）
用法:
  python3 tools/capability-trend.py record [--notify]   # 记录本月快照（客观指标+沿用评分）
  python3 tools/capability-trend.py report [--notify]   # 与上次快照对比，出成长表
  python3 tools/capability-trend.py set <agent> <维度> <分数> [--note "依据"]  # 复评改分
数据真源: state/capability/history/<日期>.json；最新: state/capability/latest.json
"""
import json, os, re, subprocess, sys, datetime, shutil

W = "/home/j/.openclaw/workspace"
CD = W + "/state/capability"
HIS = CD + "/history"
CLI = "/home/j/.npm-global/bin/openclaw"
DOC = W + "/docs/岗位能力细分-20261206.md"


def sh(cmd, t=90):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout or ""
    except Exception:
        return ""


def parse_doc():
    agents = {}
    if not os.path.isfile(DOC):
        return agents
    cur = None
    for line in open(DOC, encoding="utf-8"):
        m = re.match(r"^## (.+?)（([a-z0-9-]+)）· (.+?) ——", line)
        if m:
            cur = {"name": m.group(1), "id": m.group(2), "role": m.group(3), "scores": {}, "notes": {}}
            agents[cur["id"]] = cur
            continue
        m = re.match(r"^- (\S+) (\d+)｜(.*)$", line.strip())
        if m and cur:
            cur["scores"][m.group(1)] = int(m.group(2))
            cur["notes"][m.group(1)] = m.group(3)[:80]
    return agents


def cron_by_agent():
    raw = sh(CLI + " cron list --json 2>/dev/null")
    out = {}
    try:
        d = json.loads(raw)
        jobs = d if isinstance(d, list) else (d.get("jobs") or d.get("automations") or [])
        for j in jobs:
            a = j.get("agentId") or j.get("agent") or "-"
            out[a] = out.get(a, 0) + 1
    except Exception:
        pass
    return out


def obj_metrics(cron):
    cfg = {}
    try:
        cfg = json.load(open("/home/j/.openclaw/openclaw.json"))
    except Exception:
        pass
    ents = (cfg.get("agents") or {}).get("entries", {})
    res = {}
    for aid, v in ents.items():
        ws = (v or {}).get("workspace") or ""
        t = os.path.join(ws, "tools")
        n = 0
        if os.path.isdir(t):
            n = len([f for f in os.listdir(t) if not f.startswith(("_", ".")) and f != "__pycache__"])
        res[aid] = {"tools": n, "cron": cron.get(aid, 0)}
    return res


def load(path):
    try:
        return json.load(open(path))
    except Exception:
        return None


def record(notify=False):
    os.makedirs(HIS, exist_ok=True)
    prev = load(CD + "/latest.json")
    base = parse_doc()
    obj = obj_metrics(cron_by_agent())
    agents = {}
    for aid, a in base.items():
        p = (prev or {}).get("agents", {}).get(aid, {})
        agents[aid] = {"name": a["name"], "role": a["role"],
                       "scores": dict(p.get("scores") or a["scores"]),
                       "notes": dict(p.get("notes") or a["notes"]),
                       "obj": obj.get(aid, {"tools": 0, "cron": 0})}
    # 保留已从 doc 消失但台账里有的
    for aid, p in ((prev or {}).get("agents") or {}).items():
        if aid not in agents:
            agents[aid] = {"name": p.get("name"), "role": p.get("role"),
                           "scores": p.get("scores", {}), "notes": p.get("notes", {}),
                           "obj": obj.get(aid, {"tools": 0, "cron": 0})}
    snap = {"date": datetime.date.today().isoformat(),
            "at": datetime.datetime.now().strftime("%F %T"),
            "skills_total": len([d for d in os.listdir("/home/j/.openclaw/shared-skills") if not d.startswith(".")]),
            "agents": agents}
    json.dump(snap, open(CD + "/latest.json", "w"), ensure_ascii=False, indent=1)
    json.dump(snap, open(HIS + "/" + snap["date"] + ".json", "w"), ensure_ascii=False, indent=1)
    msg = "已记录 " + snap["date"] + " 能力快照：" + str(len(agents)) + " 个管家、技能 " + str(snap["skills_total"]) + " 个"
    print(msg)
    if notify:
        sh("bash " + W + "/tools/notify.sh " + json.dumps("【能力记录】" + msg, ensure_ascii=False))
    return 0


def setscore(args):
    aid, dim, val = args[0], args[1], int(args[2])
    note = ""
    if "--note" in args:
        note = args[args.index("--note") + 1]
    snap = load(CD + "/latest.json") or {"agents": {}}
    a = snap["agents"].get(aid)
    if not a:
        print("没有这个管家：" + aid)
        return 2
    old = a["scores"].get(dim)
    a["scores"][dim] = val
    if note:
        a["notes"][dim] = note[:80]
    a.setdefault("changes", []).append({"at": datetime.date.today().isoformat(), "dim": dim, "from": old, "to": val, "note": note[:120]})
    json.dump(snap, open(CD + "/latest.json", "w"), ensure_ascii=False, indent=1)
    print("已改 %s %s：%s → %s" % (aid, dim, old, val))
    return 0


def report(notify=False):
    snap = load(CD + "/latest.json")
    if not snap:
        print("还没有快照，先 record")
        return 2
    files = sorted([f for f in os.listdir(HIS) if f.endswith(".json")]) if os.path.isdir(HIS) else []
    prev = None
    for f in reversed(files):
        if f != snap["date"] + ".json":
            prev = load(HIS + "/" + f)
            break
    rows = []
    for aid, a in snap["agents"].items():
        b = ((prev or {}).get("agents") or {}).get(aid, {})
        s_now = sum(a["scores"].values()); s_old = sum(b.get("scores", {}).values()) or s_now
        t_now = a["obj"]["tools"]; t_old = (b.get("obj") or {}).get("tools", t_now)
        c_now = a["obj"]["cron"]; c_old = (b.get("obj") or {}).get("cron", c_now)
        rows.append({"id": aid, "name": a["name"], "role": a["role"],
                     "score": int(s_now / max(1, len(a["scores"]))),
                     "score_delta": int((s_now - s_old) / max(1, len(a["scores"]))) if prev else 0,
                     "tools": t_now, "tools_delta": t_now - t_old,
                     "cron": c_now, "cron_delta": c_now - c_old})
    rows.sort(key=lambda r: -(r["tools_delta"] * 2 + r["cron_delta"] * 5 + r["score_delta"]))
    L = ["# 能力成长报告 " + snap["date"], "",
         "> 与上次快照（" + ((prev or {}).get("date") or "无") + "）对比。客观项=工具数/定时任务数变化，主观项=复评分变化。", ""]
    L.append("## 成长最快的 8 个")
    for r in rows[:8]:
        L.append("- %s（%s）：评分 %d（%+d）｜工具 %d（%+d）｜cron %d（%+d）" % (r["name"], r["role"], r["score"], r["score_delta"], r["tools"], r["tools_delta"], r["cron"], r["cron_delta"]))
    L.append("")
    L.append("## 全部管家")
    for r in rows:
        L.append("- %s（%s）评分 %d｜工具 %d｜cron %d" % (r["name"], r["role"], r["score"], r["tools"], r["cron"]))
    L.append("")
    out = W + "/docs/能力成长-" + snap["date"] + ".md"
    open(out, "w").write("\n".join(L))
    top = rows[0] if rows else None
    msg = "【能力成长】" + snap["date"] + " 快照 " + str(len(rows)) + " 个管家，技能 " + str(snap.get("skills_total")) + " 个"
    if prev and top:
        msg += "；成长最快：" + top["name"] + "（工具%+d，评分%+d）" % (top["tools_delta"], top["score_delta"])
    msg += "。明细 " + out
    print(msg)
    if notify:
        sh("bash " + W + "/tools/notify.sh " + json.dumps(msg, ensure_ascii=False))
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    rest = sys.argv[2:]
    if cmd == "record":
        return record("--notify" in rest)
    if cmd == "report":
        return report("--notify" in rest)
    if cmd == "set":
        return setscore(rest)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
