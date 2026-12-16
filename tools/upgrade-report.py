#!/usr/bin/env python3
"""upgrade-report.py —— 升级报告生成器（每次升级后必须出，零 token）
数据源：state/rollback/pkg/<时间戳>/<venv>/{freeze-before,freeze-after,smoke.log}
        state/work/pkgup/applied.jsonl（批次与结果）
        state/work/component-status.json（npm / yt-dlp / apt 现状）
用法：python3 tools/upgrade-report.py [--date YYYY-MM-DD] [--push] [--json]
输出：docs/升级报告-<日期>.md + state/work/upgrade-reports.jsonl
判定：smoke.log 里 SMOKE_OK 数 >0 且无 SMOKE_FAIL 且 result=ok → 合格
"""
import argparse, glob, json, os, re, subprocess, sys, time

W = "/home/j/.openclaw/workspace"
ROLL = os.path.join(W, "state/rollback/pkg")
APPLIED = os.path.join(W, "state/work/pkgup/applied.jsonl")
CSTAT = os.path.join(W, "state/work/component-status.json")
LEDGER = os.path.join(W, "state/work/upgrade-reports.jsonl")
ENV = dict(os.environ, PATH="/home/j/.npm-global/bin:/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")


def read_freeze(p):
    d = {}
    try:
        for line in open(p, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if "==" in line:
                n, v = line.split("==", 1)
                d[n.strip().lower()] = v.strip()
    except FileNotFoundError:
        pass
    return d


def applied_records():
    out = []
    try:
        for line in open(APPLIED, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    return out


def batch_dirs(day):
    pat = os.path.join(ROLL, day.replace("-", "") + "-*", "*")
    return sorted(glob.glob(pat))


def smoke_result(d):
    p = os.path.join(d, "smoke.log")
    ok = fail = 0
    first_fail = ""
    try:
        txt = open(p, encoding="utf-8", errors="ignore").read()
    except FileNotFoundError:
        return None, 0, 0, "no-smoke-log"
    ok = len(re.findall(r"^SMOKE_OK", txt, re.M))
    fails = re.findall(r"^SMOKE_FAIL.*", txt, re.M)
    fail = len(fails)
    if fails:
        first_fail = fails[0][:160]
    return (ok > 0 and fail == 0), ok, fail, first_fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    day = a.date
    recs = [r for r in applied_records() if str(r.get("at", "")).startswith(day)]
    rec_by = {}
    for r in recs:
        key = (r.get("venv"), r.get("batch"))
        rec_by[key] = r

    items = []
    for d in batch_dirs(day):
        venv = os.path.basename(d)
        before = read_freeze(os.path.join(d, "freeze-before.txt"))
        after = read_freeze(os.path.join(d, "freeze-after.txt"))
        if not after or not os.path.exists(os.path.join(d, "smoke.log")):
            continue  # 进行中的批次（还没 freeze-after / 没冒烟）不计入报告
        changed, added, removed = [], [], []
        for k, v in after.items():
            if k not in before:
                added.append("%s==%s" % (k, v))
            elif before[k] != v:
                changed.append("%s %s→%s" % (k, before[k], v))
        for k in before:
            if k not in after:
                removed.append("%s(移除 %s)" % (k, before[k]))
        ok, nok, nfail, ffail = smoke_result(d)
        batch = ""
        rec = None
        for (rv, rb), r in rec_by.items():
            if rv == venv and str(r.get("dir", "")).endswith(d):
                rec, batch = r, rb
        if rec is None:
            for (rv, rb), r in rec_by.items():
                if rv == venv:
                    rec, batch = r, rb
        verdict = "合格" if (ok and (rec or {}).get("result") == "ok") else ("不合格/已回滚" if nfail else "待核")
        items.append({"venv": venv, "batch": batch or os.path.basename(os.path.dirname(d)),
                      "dir": d, "verdict": verdict, "smoke_ok": nok, "smoke_fail": nfail,
                      "smoke_first_fail": ffail, "changed": changed, "added": added, "removed": removed,
                      "result": (rec or {}).get("result", "?")})

    cstat = {}
    try:
        cstat = json.load(open(CSTAT, encoding="utf-8"))
    except Exception:
        pass
    npm = ((cstat.get("applied") or {}).get("npm") or [])
    yt = (cstat.get("applied") or {}).get("ytdlp")
    apt = cstat.get("apt") or {}

    total = len(items)
    good = sum(1 for i in items if i["verdict"] == "合格")
    bad = total - good

    L = []
    L.append("# 升级报告 · %s" % day)
    L.append("")
    L.append("**结论：%s**（批次 %d 个，合格 %d，不合格 %d；npm 包升级 %d 个，yt-dlp %s）"
             % ("全部合格" if bad == 0 and total > 0 else ("存在不合格，已按快照回滚" if bad else "本日无批次升级"),
                total, good, bad, len(npm), ("已更新" if (yt or {}).get("ok") else "无变化")))
    L.append("")
    if items:
        L.append("## 一、依赖批次（逐个执行，每个都有独立快照）")
        for i in items:
            L.append("")
            L.append("### %s / %s —— %s" % (i["venv"], i["batch"], i["verdict"]))
            L.append("- 冒烟：通过 %d 项，失败 %d 项%s" % (i["smoke_ok"], i["smoke_fail"], ("；首个失败：" + i["smoke_first_fail"]) if i["smoke_first_fail"] else ""))
            L.append("- 回滚点：%s（venv.hl 硬链接快照 + freeze 前后对照）" % os.path.relpath(i["dir"], W))
            if i["changed"]:
                L.append("- 版本变化：" + "；".join(i["changed"][:12]))
            if i["added"]:
                L.append("- 新增：" + "；".join(i["added"][:8]))
            if i["removed"]:
                L.append("- 移除：" + "；".join(i["removed"][:8]))
            if not (i["changed"] or i["added"] or i["removed"]):
                L.append("- 版本变化：无（同版本重装/校验）")
    if npm or yt:
        L.append("")
        L.append("## 二、全局工具（npm / yt-dlp）")
        for x in npm:
            L.append("- %s %s → %s %s%s" % (x.get("name"), x.get("from"), x.get("to"),
                                            "✅" if x.get("ok") else "❌",
                                            ("（冒烟：" + (x.get("smoke") or "无输出") + "）") if x.get("smoke") else ""))
        if yt:
            L.append("- yt-dlp：%s（备份 %s）" % ("升级成功 → " + str(yt.get("current")) if yt.get("ok") else "失败已回滚", yt.get("backup", "")))
    L.append("")
    L.append("## 三、未做/待批")
    sec = apt.get("security") or []
    L.append("- apt：可升级 %s 项，其中安全 %d 项%s" % (apt.get("upgradable", "未采集"), len(sec), ("（需 sudo 口令：" + ", ".join(sec[:6]) + "…）") if sec else ""))
    L.append("- openclaw 本体：走每天 08:00 窗口（正式版 + 备份完整性 + 体检 FAIL 0，失败自动回滚）")
    L.append("- ollama：成对升级，需先验 rocm 配套包，不自动")
    pend = []
    try:
        for line in open(os.path.join(W, "state/work/pkgup/plan-latest.md"), encoding="utf-8", errors="ignore"):
            if line.startswith("- [待批]"):
                pend.append(line.strip().replace("- [待批] ", ""))
    except FileNotFoundError:
        pass
    if pend:
        done_keys = set((i["venv"], (i["batch"] or "")) for i in items)
        pend = [p for p in pend if (p.split(" / ")[0], p.split(" / ")[1].split("（")[0]) not in done_keys]
    if pend:
        L.append("- 依赖批次待做 %d 个：%s" % (len(pend), "；".join(pend[:8])))
    L.append("")
    L.append("## 四、回滚方式")
    L.append("- 任一依赖批次：把对应快照目录的 venv.hl 拷回，或按 freeze-before.txt 逐条 pip install 回旧版本；命令见 tools/pkg-upgrade-apply.sh 头部。")
    L.append("- npm：按 state/work/npm-global-versions.json 快照逐条回装。")
    L.append("- yt-dlp：备份二进制在 state/backup/_bin/。")
    md = "\n".join(L) + "\n"

    out = os.path.join(W, "docs", "升级报告-%s.md" % day)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        prev_md = open(out, encoding="utf-8").read()
    except FileNotFoundError:
        prev_md = ""
    open(out, "w", encoding="utf-8").write(md)
    open(os.path.join(W, "state/work/upgrade-report-latest.md"), "w", encoding="utf-8").write(md)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%F %T"), "date": day, "batches": total,
                            "ok": good, "bad": bad, "file": out}, ensure_ascii=False) + "\n")

    if a.push and md != prev_md:
        # 2026-12-16：内容没变不再重复推（原先 pkg-upgrade-nightly + component-nightly 一天推两次）：
        # 推送带 NOTIFY_IMPORTANT=1，静音闸门 important 档放行，不再被系统桶静音吞掉
        short = "【升级报告 %s】批次 %d（合格 %d）｜npm %d｜yt-dlp %s\n%s" % (
            day, total, good, len(npm), "更新" if (yt or {}).get("ok") else "无变化", out)
        env2 = dict(ENV, NOTIFY_IMPORTANT="1", NOTIFY_AGENT="upgrade-report")
        subprocess.run(["bash", os.path.join(W, "tools/notify.sh"), short], env=env2, timeout=90)

    print(md if not a.json else json.dumps({"file": out, "batches": items, "npm": npm}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

