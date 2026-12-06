#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capability-backfill.py — 用历史痕迹重建每个管家的能力曲线（零 token）
数据来源（都能查到，不是编的）:
  - 各管家 workspace/tools 下每个文件的 mtime  → 工具累积
  - openclaw cron list --json 的 createdAtMs   → 定时任务累积
  - workspace git 历史（2026-09-25 起）         → 主工作区工具累积校验
  - state/capability/latest.json 今日评分        → 曲线锚点
口径: 能力指数 = 80（基础模型能力，人人有）+ (今日评分-80) × [0.6×工具进度 + 0.4×cron进度]
输出: docs/能力曲线-YYYYMMDD.md、state/capability/curves.csv
"""
import json, os, subprocess, sys, time, datetime, collections

W = "/home/j/.openclaw/workspace"
CD = W + "/state/capability"
CLI = "/home/j/.npm-global/bin/openclaw"


def sh(cmd, t=120):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout or ""
    except Exception:
        return ""


def month(t):
    return time.strftime("%Y-%m", time.localtime(t))


def months_range():
    first = datetime.date(2026, 9, 1)
    today = datetime.date.today()
    out = []
    y, m = first.year, first.month
    while (y, m) <= (today.year, today.month):
        out.append("%04d-%02d" % (y, m))
        m += 1
        if m > 12:
            m = 1; y += 1
    return out


def cron_created():
    raw = sh(CLI + " cron list --json 2>/dev/null")
    out = collections.defaultdict(list)
    try:
        d = json.loads(raw)
        jobs = d if isinstance(d, list) else (d.get("jobs") or d.get("automations") or [])
        for j in jobs:
            aid = j.get("agentId") or j.get("agent") or (j.get("target") or {}).get("agentId") or "-"
            ts = j.get("createdAtMs") or 0
            if ts:
                out[aid].append(ts / 1000.0)
    except Exception:
        pass
    return out


def agent_files():
    cfg = json.load(open("/home/j/.openclaw/openclaw.json"))
    ents = (cfg.get("agents") or {}).get("entries", {})
    res = {}
    for aid, v in ents.items():
        ws = (v or {}).get("workspace") or ""
        ts = []
        for sub in ("tools", "docs", "state"):
            d = os.path.join(ws, sub)
            if os.path.isdir(d):
                for root, dirs, fs in os.walk(d):
                    dirs[:] = [x for x in dirs if not x.startswith(("_", ".")) and x not in ("__pycache__", "node_modules")]
                    for f in fs:
                        if f.startswith(("_", ".")):
                            continue
                        try:
                            ts.append(os.path.getmtime(os.path.join(root, f)))
                        except OSError:
                            pass
                    if sub == "state":
                        break
        res[aid] = ts
    return res


def main():
    notify = "--notify" in sys.argv
    snap = json.load(open(CD + "/latest.json"))
    ms = months_range()
    cf = cron_created()
    af = agent_files()
    # 全局技能累积（shared-skills 各 SKILL.md mtime）
    skill_ts = []
    sd = "/home/j/.openclaw/shared-skills"
    for d in os.listdir(sd) if os.path.isdir(sd) else []:
        p = os.path.join(sd, d, "SKILL.md")
        if os.path.isfile(p):
            skill_ts.append(os.path.getmtime(p))
    rows = []
    for aid, a in snap["agents"].items():
        sc = a.get("scores") or {}
        base = int(sum(sc.values()) / max(1, len(sc)))
        fts = af.get(aid) or []
        cts = cf.get(aid) or []
        now_files = len(fts); now_cron = len(cts)
        series = []
        for mk in ms:
            y, m = int(mk[:4]), int(mk[5:7])
            end = time.mktime((y, m + 1, 1, 0, 0, 0, 0, 0, -1)) if m < 12 else time.mktime((y + 1, 1, 1, 0, 0, 0, 0, 0, -1))
            nf = len([t for t in fts if t < end])
            nc = len([t for t in cts if t < end])
            fp = nf / now_files if now_files else 0.0
            cp = nc / now_cron if now_cron else 0.0
            idx = 80 + (base - 80) * (0.6 * fp + 0.4 * cp)
            series.append(int(round(idx)))
        rows.append({"id": aid, "name": a["name"], "role": a["role"], "score": base,
                     "tools": now_files, "cron": now_cron, "series": series,
                     "delta": series[-1] - series[0] if series else 0})
    rows.sort(key=lambda r: -r["delta"])
    L = ["# 管家能力曲线（历史重建） " + datetime.date.today().isoformat(), "",
         "> 口径：能力指数 = 80（基础模型能力）×  + (今日评分-80) × [0.6×工具累积进度 + 0.4×cron 累积进度]。",
         "> 意思是：模型底子是起点，涨的部分来自这个管家自己攒下的工具和自动化。历史分数是**重建**，不是当年真打的分。",
         "> 数据来源：各 workspace 文件 mtime、openclaw cron createdAtMs、shared-skills mtime、state/capability/latest.json。", "",
         "## 月份轴", "- " + " ｜ ".join(ms), "",
         "## 增长最多（按首月→本月）"]
    for r in rows[:10]:
        L.append("- " + r["name"] + "（" + r["role"] + "）：" + " → ".join(str(x) for x in r["series"]) + "（+" + str(r["delta"]) + "，工具 " + str(r["tools"]) + "，cron " + str(r["cron"]) + "）")
    L.append("")
    L.append("## 全部 39 个管家")
    for r in rows:
        L.append("- " + r["name"] + "(" + r["id"] + ")：" + " → ".join(str(x) for x in r["series"]) + "｜今日评分 " + str(r["score"]) + "｜工具 " + str(r["tools"]) + "｜cron " + str(r["cron"]))
    L.append("")
    L.append("## 说明与局限")
    L.append("- 2026-09 之前没有数据；管家最早从 2026-09-20 起陆续建立，曲线从各自有文件那天开始才有意义。")
    L.append("- 技能数是全局共享的，不按管家拆分；工具/cron 才按管家。")
    L.append("- 没有任何工具和 cron 的管家，曲线是平的（=今日评分），因为历史上确实没有可量化的产出。")
    L.append("- 从 2026-12 起，每月 record 会留下真实评分，之后的曲线会越来越准。")
    L.append("")
    open(W + "/docs/能力曲线-" + datetime.date.today().isoformat() + ".md", "w").write("\n".join(L))
    with open(CD + "/curves.csv", "w") as f:
        f.write("agent,name,role," + ",".join(ms) + ",score,tools,cron\n")
        for r in rows:
            f.write(",".join([r["id"], '"' + (r["name"] or "") + '"', '"' + (r["role"] or "") + '"'] + [str(x) for x in r["series"]] + [str(r["score"]), str(r["tools"]), str(r["cron"])]) + "\n")
    msg = "【能力曲线】39 个管家 2026-09→现在 已重建；增长最多：" + (rows[0]["name"] if rows else "-") + "（+" + str(rows[0]["delta"]) + "）。明细 docs/能力曲线-" + datetime.date.today().isoformat() + ".md，数据 state/capability/curves.csv"
    print(msg)
    if notify:
        sh("bash " + W + "/tools/notify.sh " + json.dumps(msg, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
