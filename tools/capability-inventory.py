#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capability-inventory.py — 能力清单快照 + 变化对比 + 缺口（零 token）
用法: python3 tools/capability-inventory.py [--notify] [--quiet]
产出: docs/能力清单.md、state/work/capabilities/latest.json、state/work/capabilities/<日期>.json
"""
import json, os, subprocess, time, datetime, glob, sys

W = "/home/j/.openclaw/workspace"
CLI = "/home/j/.npm-global/bin/openclaw"
SK = "/home/j/.openclaw/shared-skills"
CD = W + "/state/work/capabilities"
DOC = W + "/docs/能力清单.md"


def sh(cmd, t=90):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return p.stdout or ""
    except Exception:
        return ""


def tools_scan():
    files = []
    for root, dirs, fs in os.walk(W + "/tools"):
        dirs[:] = [d for d in dirs if not any(x in d for x in (".git", "__pycache__", "node_modules", "venv", "models", "py-tts", "lo")) and not d.startswith("_")]
        for f in fs:
            if f.endswith((".py", ".sh", ".js", ".md", ".json")):
                p = os.path.join(root, f)
                try:
                    files.append((os.path.relpath(p, W), os.path.getmtime(p)))
                except OSError:
                    pass
    now = time.time()
    ext = {}
    for p, _ in files:
        e = os.path.splitext(p)[1]
        ext[e] = ext.get(e, 0) + 1
    recent7 = sorted([p for p, m in files if now - m < 7 * 86400])
    recent30 = sorted([p for p, m in files if now - m < 30 * 86400])
    return {"count": len(files), "by_ext": ext, "recent7": recent7[:40], "recent30": recent30[:80], "files": [p for p, _ in files]}


def skills_scan():
    out = []
    if os.path.isdir(SK):
        for d in sorted(os.listdir(SK)):
            p = os.path.join(SK, d)
            if not os.path.isdir(p) or d.startswith("."):
                continue
            sk = os.path.join(p, "SKILL.md")
            m = os.path.getmtime(sk) if os.path.isfile(sk) else os.path.getmtime(p)
            out.append({"name": d, "mtime": m,
                        "selftest": os.path.isfile(os.path.join(p, "selftest.sh")),
                        "scripts": os.path.isdir(os.path.join(p, "scripts"))})
    return out


def nodes_scan():
    raw = sh(CLI + " nodes status --json 2>/dev/null")
    res = []
    try:
        d = json.loads(raw)
        for n in (d.get("nodes") or d.get("items") or []):
            res.append({"name": n.get("displayName"), "connected": bool(n.get("connected")),
                        "version": n.get("version"), "caps": n.get("caps") or []})
    except Exception:
        pass
    return res


def count_cron():
    raw = sh("python3 /home/j/.openclaw/workspace/tools/cron-list-effective.py 2>/dev/null", 150)
    try:
        d = json.loads(raw)
        return len(d.get("jobs", []))
    except Exception:
        return 0


def count_timers():
    lines = sh("systemctl --user list-timers --all --no-pager 2>/dev/null").splitlines()
    return max(0, len([l for l in lines if ".timer" in l]))


def main():
    quiet = "--quiet" in sys.argv
    notify = "--notify" in sys.argv
    os.makedirs(CD, exist_ok=True)
    cfg = {}
    try:
        cfg = json.load(open("/home/j/.openclaw/openclaw.json"))
    except Exception:
        pass
    agents = len(((cfg.get("agents") or {}).get("entries") or {}))
    channels = list(cfg.get("channels") or {})
    policy = {}
    try:
        policy = json.load(open(W + "/state/model/policy.json"))
    except Exception:
        pass
    models = {"primary": policy.get("primary"), "fallbacks": len(policy.get("fallbacks") or []),
              "advisors": list((policy.get("advisor") or {}).keys())}
    t = tools_scan()
    sk = skills_scan()
    snap = {"at": datetime.datetime.now().strftime("%F %T"),
            "tools": t, "skills": sk, "agents": agents, "channels": channels,
            "models": models, "nodes": nodes_scan(),
            "cron": count_cron(), "timers": count_timers()}

    prev = None
    latest = CD + "/latest.json"
    if os.path.isfile(latest):
        try:
            prev = json.load(open(latest))
        except Exception:
            prev = None

    def names(lst):
        return {x if isinstance(x, str) else x.get("name") for x in (lst or [])}

    diff = {"new_skills": [], "gone_skills": [], "new_tools": [], "new_nodes": [], "deltas": {}}
    if prev:
        ps, cs = names(prev.get("skills")), names(snap["skills"])
        diff["new_skills"] = sorted(cs - ps)
        diff["gone_skills"] = sorted(ps - cs)
        pt, ct = set(prev.get("tools", {}).get("files") or []), set(snap["tools"]["files"])
        diff["new_tools"] = sorted(ct - pt)[:30]
        pn = {n.get("name") for n in prev.get("nodes") or []}
        cn = {n.get("name") for n in snap["nodes"]}
        diff["new_nodes"] = sorted(cn - pn)
        for k in ("agents", "cron", "timers"):
            diff["deltas"][k] = snap[k] - (prev.get(k) or 0)
        diff["deltas"]["tools"] = snap["tools"]["count"] - (prev.get("tools", {}).get("count") or 0)

    gaps = {
        "skills_no_selftest": [s["name"] for s in sk if not s["selftest"]],
        "nodes_offline": [n["name"] for n in snap["nodes"] if not n["connected"]],
    }
    snap["diff"] = diff
    snap["gaps"] = gaps

    day = datetime.date.today().isoformat()
    json.dump(snap, open(latest, "w"), ensure_ascii=False, indent=1)
    json.dump(snap, open(CD + "/" + day + ".json", "w"), ensure_ascii=False, indent=1)

    L = []
    L.append("# 果果能力清单（自动快照 " + snap["at"] + "）")
    L.append("")
    L.append("> 由 tools/capability-inventory.py 生成，零 token，每周日 20:10 自动推送变化。手工判断的边界见 docs/果果能力边界-20261206.md。")
    L.append("")
    L.append("## 总量")
    L.append("- 工具/脚本文件：" + str(t["count"]) + "（" + ", ".join(k + " " + str(v) for k, v in sorted(t["by_ext"].items())) + "）")
    L.append("- 共享技能：" + str(len(sk)) + " 个（带 selftest：" + str(len([s for s in sk if s["selftest"]])) + "）")
    L.append("- 管家：" + str(agents) + " 个 ｜ 渠道：" + ", ".join(channels))
    L.append("- 定时任务：" + str(snap["cron"]) + " 个 cron ｜ " + str(snap["timers"]) + " 个 systemd timer")
    L.append("- 模型：主 " + str(models["primary"]) + "，备用 " + str(models["fallbacks"]) + " 条，顾问 " + ", ".join(map(str, models["advisors"])))
    L.append("- 节点：" + ", ".join("%s(%s%s)" % (n["name"], n["version"], "" if n["connected"] else ",离线") for n in snap["nodes"]))
    L.append("")
    L.append("## 本次变化")
    if not prev:
        L.append("- 首次快照，无对比基线。")
    else:
        dd = [k + ("+" if v > 0 else "") + str(v) for k, v in diff["deltas"].items() if v]
        L.append("- 数量变化：" + ("，".join(dd) if dd else "无"))
        L.append("- 新增技能：" + (", ".join(diff["new_skills"]) or "无"))
        L.append("- 消失技能：" + (", ".join(diff["gone_skills"]) or "无"))
        L.append("- 新增工具：" + (", ".join(diff["new_tools"][:15]) or "无"))
        L.append("- 新增节点：" + (", ".join(diff["new_nodes"]) or "无"))
    L.append("")
    L.append("## 近 7 天新增/改动（工具）")
    for p in t["recent7"][:25]:
        L.append("- " + p)
    L.append("")
    L.append("## 缺口（下周升级候选）")
    L.append("- 无 selftest 的技能：" + str(len(gaps["skills_no_selftest"])) + " 个 → " + ", ".join(gaps["skills_no_selftest"][:12]))
    L.append("- 离线节点：" + (", ".join(gaps["nodes_offline"]) or "无"))
    L.append("")
    L.append("## 全部技能")
    L.append(", ".join(s["name"] for s in sk))
    L.append("")
    open(DOC, "w").write("\n".join(L))

    summary = "能力快照：" + str(t["count"]) + " 个工具、" + str(len(sk)) + " 个技能、" + str(agents) + " 管家、" + str(snap["cron"] + snap["timers"]) + " 定时任务"
    if prev:
        ch = []
        if diff["new_skills"]:
            ch.append("新技能 " + ", ".join(diff["new_skills"]))
        if diff["new_tools"]:
            ch.append("新工具 " + str(len(diff["new_tools"])) + " 个")
        if diff["new_nodes"]:
            ch.append("新节点 " + ", ".join(diff["new_nodes"]))
        summary += "；变化：" + ("；".join(ch) if ch else "无")
    if not quiet:
        print(summary)
    if notify:
        msg = "【能力周报】" + summary + "。缺口：无自检技能 " + str(len(gaps["skills_no_selftest"])) + " 个，离线节点 " + (", ".join(gaps["nodes_offline"]) or "无") + "。明细 docs/能力清单.md"
        sh("bash " + W + "/tools/notify.sh " + json.dumps(msg, ensure_ascii=False), 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
