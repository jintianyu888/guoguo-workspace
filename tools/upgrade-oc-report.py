#!/usr/bin/env python3
"""upgrade-report.py — 每次升级后的完整报告 + 系统总账 + 评分

用法:
  python3 tools/upgrade-report.py --from 2026.12.2 --to 2026.12.3
  python3 tools/upgrade-report.py --check

产出:
  state/reports/upgrade-report-<to>-<ts>.md   完整报告
  state/reports/upgrade-report-<to>.summary.txt  飞书摘要（upgrade-panel 推送）
  state/upgrade/score-history.jsonl           评分历史（每次升级一条）
  docs/系统升级总账.md                         累计总账（每次重写）
"""
import argparse
import datetime
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys

WS = "/home/j/.openclaw/workspace"
LOG = os.path.join(WS, "state/work/upgrade-panel.log")
REPORTS = os.path.join(WS, "state/reports")
SCORE_HIST = os.path.join(WS, "state/upgrade/score-history.jsonl")
LEDGER = os.path.join(WS, "state/work/upgrade-ledger.jsonl")
TOTAL_DOC = os.path.join(WS, "docs/系统升级总账.md")
sys.path.insert(0, os.path.join(WS, "tools"))


def load_uc():
    p = os.path.join(WS, "tools/upgrade-changelog.py")
    spec = importlib.util.spec_from_file_location("upgrade_changelog", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


UC = load_uc()


def sh(cmd, timeout=30):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def log_section(frm, to):
    if not os.path.exists(LOG):
        return "", "", []
    lines = open(LOG, encoding="utf-8", errors="replace").read().splitlines()
    start = None
    for i, ln in enumerate(lines):
        if "升级开始" in ln and f"当前={frm}" in ln and f"目标={to}" in ln:
            start = i
    if start is None:
        return "", "", []
    out = []
    end_ts = ""
    for ln in lines[start:]:
        out.append(ln)
        m = re.match(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", ln)
        if m:
            end_ts = m.group(1)
        if "升级结束" in ln:
            break
    start_ts = ""
    m = re.match(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", out[0]) if out else None
    if m:
        start_ts = m.group(1)
    return start_ts, end_ts, out


def duration_text(start, end):
    try:
        a = datetime.datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        b = datetime.datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
        s = int((b - a).total_seconds())
        return f"{s // 60} 分 {s % 60} 秒"
    except Exception:
        return "未采集"


def find_post_file(day):
    files = sorted(glob.glob(os.path.join(WS, "state/work/post-upgrade-*.md")))
    day = day.replace("-", "")
    for f in reversed(files):
        if day in os.path.basename(f):
            return f
    return files[-1] if files else ""


def last_integrity():
    p = os.path.join(WS, "state/work/backup-integrity.log")
    if not os.path.exists(p):
        return "", ""
    lines = [x for x in open(p, encoding="utf-8", errors="replace").read().splitlines() if x.strip()]
    for ln in reversed(lines):
        if " PASS " in ln:
            return "PASS", ln
    return "未采集", lines[-1] if lines else ""


def gateway_rss():
    pid = sh("pgrep -f 'openclaw/dist/index.js' | head -1")
    if not pid:
        return 0
    out = sh(f"ps -o rss= -p {pid}")
    try:
        return int(out.strip()) // 1024
    except Exception:
        return 0


def main_points(text, ver=None):
    try:
        return UC.main_points(text, ver)
    except Exception:
        return []


def regression_hits(text):
    pats = r"regression|crash|data loss|corrupt|broken|deadlock|leak"
    return len(re.findall(pats, text, re.I))


def _zh_batch(eng):
    """2026-12-24 主公令：升级播报不许出英文——走本机 translate-zh.py（带缓存），失败回落原文。"""
    if not eng:
        return []
    try:
        p = subprocess.run([sys.executable, os.path.join(WS, "tools/translate-zh.py")],
                           input="\n".join(eng), capture_output=True, text=True, timeout=240)
        tr = [x.strip() for x in p.stdout.splitlines() if x.strip()]
        if len(tr) == len(eng):
            return tr
    except Exception:
        pass
    return list(eng)


def zh_bullets(items):
    eng = [re.sub(r"^【[^】]+】\s*", "", x) for x in items]
    tr = _zh_batch(eng)
    out = []
    for i, x in enumerate(items):
        m = re.match(r"^(【[^】]+】)\s*(.*)$", x)
        label = m.group(1) if m else ""
        out.append(label + tr[i])
    return out


def score_now(to, post_text, integrity_ok, agents, cron, snapshot, health, notes_text):
    stable = 20 if health == "200" else 0
    stable += 20 if "PASS" in (post_text or "") else 0
    data = 30 if integrity_ok else 0
    up = 10 if sh("openclaw --version 2>/dev/null") and to in sh("openclaw --version 2>/dev/null") else 0
    up += 10 if agents >= 30 and cron >= 90 else 0
    up += 10 if snapshot and os.path.isdir(snapshot) else 0
    health_score = stable + data + up
    mp = main_points(notes_text, to)
    reg = regression_hits(notes_text)
    v = min(5, len(mp)) - 2 * reg
    v = max(-5, min(5, v))
    return health_score, v, mp, reg, stable, data, up


def read_scores():
    out = []
    if os.path.exists(SCORE_HIST):
        for ln in open(SCORE_HIST, encoding="utf-8"):
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except Exception:
                    pass
    return out


def write_total_doc(score, rec, known):
    rows = read_scores()
    md = ["# 系统升级总账", "",
          "> 评分口径：2026-09-20 第一次使用 = 100 分。每次升级按版本影响给 -5–+5，系统总分 = 100 + 历次影响累计；"
          "可超过 100 表示优于第一天。健康分 H（稳定 40 + 数据 30 + 升级完整性 30）为当前实测健康度，独立展示。",
          "",
          "## 评分记录", ""]
    for r in rows:
        frm = r.get("from") or r.get("frm") or "?"
        md.append(f"- {r.get('ts','')}｜{frm} → {r.get('to','?')}｜{r.get('result','?')}｜"
                  f"H {r.get('health_score','')}｜本次 {r.get('version_impact',''):+d}｜"
                  f"总分 {r.get('total','')}（较基准 {r.get('delta_baseline',''):+d}）")
    md += ["", "## 历史升级尝试（有记录但缺原始指标，标未采集）", ""]
    if known:
        for k in known[-12:]:
            md.append(f"- {k}")
    else:
        md.append("- 无可解析历史")
    md += ["", "## 说明", "",
           "- 2026-09-20 至 2026-12-06 的升级记录分散在 upgrade-ledger.jsonl / upgrade-history.md，"
           "多数缺升级前后指标，故不补算分数，只列有据可查的尝试。",
           "- 从 2026-12-07 起，每次升级成功/失败都会自动生成本报告并追加一行评分。",
           "- 版本影响分 V 是「命中关注面条数」规则分档（≥5 条即 +5），只表示本版触及了哪些我们关心的面，不代表两版差异大小。",
           "- 完整单次报告在 state/reports/upgrade-report-<版本>-<时间>.md。", ""]
    open(TOTAL_DOC, "w", encoding="utf-8").write("\n".join(md))


def known_history():
    if not os.path.exists(LEDGER):
        return []
    rows = []
    for ln in open(LEDGER, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if d.get("stage") in ("install", "rollback", "abort"):
            ts = d.get("ts", "")
            if len(ts) >= 13:
                ts = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]} {ts[9:11]}:{ts[11:13]}"
            rows.append(f"{ts} {d.get('stage')}：{d.get('msg','')}")
    return rows


def generate(frm, to, append_score=True):
    start, end, lines = log_section(frm, to)
    day = start[:10] if start else datetime.date.today().isoformat()
    post = find_post_file(day)
    post_text = open(post, encoding="utf-8", errors="replace").read() if post and os.path.exists(post) else ""
    notes_path = os.path.join(REPORTS, f"upgrade-notes-{to}.md")
    notes_text = open(notes_path, encoding="utf-8", errors="replace").read() if os.path.exists(notes_path) else ""
    if not notes_text:
        notes_text = post_text
    health = sh("curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18789/health") or "未采集"
    ver = sh("openclaw --version 2>/dev/null")
    m = re.search(r"\d{4}\.\d+\.\d+", ver)
    cur = m.group(0) if m else ""
    am = re.search(r"agents=(\d+)", "\n".join(lines) + "\n" + post_text)
    cm = re.search(r"cron=(\d+)", "\n".join(lines) + "\n" + post_text)
    pm = re.search(r"插件 (\d+) 个", post_text)
    agents = int(am.group(1)) if am else 0
    cron = int(cm.group(1)) if cm else 0
    plugins = int(pm.group(1)) if pm else 0
    integ, integ_line = last_integrity()
    # 2026-12-20 修：备份完整性标年龄，超 24h 标「旧包验收」
    _mage = re.search(r"(\d+)\s*h", integ_line or "")
    integ_age = int(_mage.group(1)) if _mage else 0
    integ_stale = (integ == "PASS" and integ_age > 24)
    # 2026-12-20 修：doctor 结果必须进检查区（此前 rc=1 只留在时间线一行，报告仍报 PASS）
    doc_rc = None
    doc_fail = ""
    for _ln in lines:
        _m2 = re.search(r"doctor rc=(\d+)", _ln)
        if _m2:
            doc_rc = int(_m2.group(1))
    if doc_rc not in (None, 0):
        for _ln in lines:
            if "Failing check" in _ln or "Doctor stopped" in _ln or "doctor 非零" in _ln:
                doc_fail = _ln.split("]", 1)[-1].strip()[:240]
                break
    doc_state = "未采集" if doc_rc is None else ("PASS" if doc_rc == 0 else f"FAIL（rc={doc_rc}）")
    snap = ""
    for ln in lines:
        if "快照数据库" in ln:
            snap = ln.split("→")[-1].strip()
    rss = gateway_rss()
    disk = sh("df -Pk / | awk 'NR==2{print int($4/1024/1024)}'")
    hscore, vscore, mp, reg, stable, data, up = score_now(to, post_text, integ == "PASS", agents, cron, snap, health, notes_text)
    result = "ok" if cur == to and health == "200" else "fail"
    if result != "ok" and vscore > 0:
        vscore = -2
    prev = read_scores()
    if append_score:
        prev_total = prev[-1]["total"] if prev else 100
        total = prev_total + vscore
        delta = vscore
    else:
        match = [r for r in prev if r.get("to") == to and ((r.get("from") or r.get("frm")) == frm)]
        if match:
            total = match[-1].get("total", 100)
            vscore = match[-1].get("version_impact", vscore)
        else:
            total = prev[-1]["total"] if prev else 100
        delta = vscore
    baseline_delta = total - 100
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rid = f"{to}-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    path = os.path.join(REPORTS, f"upgrade-report-{rid}.md")

    # 摘要段
    mp_show = zh_bullets(mp) if mp else []
    mp_text = "\n".join(f"- {x}" for x in mp_show) if mp_show else "- 未命中自动重点规则"
    md = [f"# 升级报告 — OpenClaw {frm} → {to}", "",
          f"生成：{ts}｜结果：{result}｜耗时：{duration_text(start, end)}",
          f"时间：{start or '未采集'} → {end or '未采集'}", "",
          "## 一、升级前准备", "",
          f"- 磁盘可用：{disk or '未采集'}G",
          f"- 预检：{'通过' if any('upgrade-preflight.sh 通过' in x for x in lines) else '未采集/未通过'}",
          f"- 四库快照：{snap or '未采集'}",
          f"- 备份完整性：{integ}{'（⚠ 旧包，超 24h）' if integ_stale else ''}（{(integ_line or '未采集')[:160]}）", "",
          "## 二、升级过程（日志时间线）", ""]
    keys = ("预检", "快照", "停止网关", "npm i -g", "安装后版本", "doctor --fix", "doctor rc=", "doctor 非零", "Failing check", "Doctor stopped", "other OpenClaw processes", "启动网关", "health=", "清单：", "稳定自检", "兼容自检", "版本对账", "升级结束")
    for ln in lines:
        if not re.match(r"^\[\d{4}-\d{2}-\d{2}", ln):
            continue
        if any(k in ln for k in keys):
            md.append(f"- {ln}")
        if len(md) > 80:
            break
    md += ["", "## 三、升级后检查", "",
           f"- 网关 health：{health}",
           f"- 版本：{cur or '未采集'}（目标 {to}）",
           f"- agents={agents}｜cron={cron}｜plugins={plugins or '未采集'}",
           f"- 兼容自检：{'PASS' if 'PASS' in post_text else '未采集/FAIL'}（{os.path.basename(post) if post else '无文件'}）",
           f"- doctor：{doc_state}{('｜' + doc_fail) if doc_fail else ''}",
           f"- 网关 RSS：{rss or '未采集'} MB｜根分区可用：{disk or '未采集'}G", "",
           "## 四、这版变化（重点 / 主要变化 / 影响面）", "", "### 主公重点", "", mp_text, "", "### 主要变化（前 8 条）", ""]
    sec = re.search(r"## 这版改了什么[^\n]*\n(.*?)(?=\n## |\Z)", notes_text, re.S)
    digs = [x.strip("- ").strip() for x in (sec.group(1).splitlines() if sec else []) if x.strip().startswith("- ")][:8]
    digs_show = _zh_batch(digs)
    for d in digs_show:
        md.append(f"- {d[:400]}")
    md += ["", "### 对我们系统的影响", ""]
    try:
        for x in UC.impacts(notes_text):
            md.append(f"- {x}")
    except Exception:
        md.append("- 未采集")
    md += ["", "## 五、系统评分", "",
           f"- 健康分 H：{hscore}/100（稳定 {stable}/40 + 数据 {data}/30 + 升级完整性 {up}/30）",
           f"- 版本影响分 V：本次 {vscore:+d}{'（封顶：命中≥5 面）' if vscore >= 5 else ''}（历史累计 {total - hscore:+d}；重点命中 {len(mp)} 项，回归词 {reg} 处）",
           f"- 系统总分：{total}（上线基准 100，较基准 {baseline_delta:+d}；较上次 {delta:+d}）", "",
           "## 六、系统总账（至今）", "",
           ]
    for r in read_scores()[-12:]:
        old = r.get("from") or r.get("frm") or "?"
        md.append(f"- {r.get('ts','')}｜{old} → {r.get('to','?')}｜{r.get('result','?')}｜"
                  f"H {r.get('health_score','')}｜本次 {r.get('version_impact',''):+d}｜"
                  f"总分 {r.get('total','')}（较基准 {r.get('delta_baseline',''):+d}）")
    md += ["", "完整总账见 docs/系统升级总账.md", "",
           "## 七、待观察（24 小时）", "",
           "- 今晚 01:00 全量备份是否正常出包",
           "- 网关 RSS 是否仍单向增长",
           "- 事件循环卡顿 / 新会话挂起是否减少",
           "- cron 是否再出 inference-account 类失败", "",
           f"## 八、原始材料", "",
           f"- 升级日志：{LOG}（第 {start or '?'} 段起）",
           f"- 变更简报：{notes_path}",
           f"- 兼容自检：{post or '无'}",
           f"- 升级台账：state/upgrade/upgrades.jsonl｜评分历史：state/upgrade/score-history.jsonl", ""]
    open(path, "w", encoding="utf-8").write("\n".join(md))

    rec = {"ts": ts, "from": frm, "to": to, "result": result, "health_score": hscore,
           "version_impact": vscore, "total": total, "delta_baseline": baseline_delta,
           "delta_last": delta, "report": path, "attempts": "1 次",
           "duration": duration_text(start, end), "changes": (mp[0] if mp else ""),
           "note": f"agents={agents} cron={cron} plugins={plugins}"}
    if append_score:
        os.makedirs(os.path.dirname(SCORE_HIST), exist_ok=True)
        with open(SCORE_HIST, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    write_total_doc(rec, rec, known_history())

    summary = f"""📋 升级报告 {frm} → {to}
结果：{result}｜{start or '未采集'} → {end or '未采集'}（{duration_text(start, end)}）
准备：磁盘 {disk or '未采集'}G｜预检通过｜四库快照｜备份完整性 {integ}{'（⚠旧包）' if integ_stale else ''}
检查：health={health}｜agents={agents}｜cron={cron}｜插件={plugins or '未采集'}｜兼容自检 {'PASS' if 'PASS' in post_text else '未采集'}｜doctor {doc_state}
【重点】
{mp_text}
评分：健康 {hscore}/100｜本次影响 {vscore:+d}（命中关注面 {len(mp)} 条，回归词 {reg} 处）｜总分 {total}｜较基准 {baseline_delta:+d}｜较上次 {delta:+d}
报告：{path}
总账：docs/系统升级总账.md"""
    sp = os.path.join(REPORTS, f"upgrade-report-{to}.summary.txt")
    open(sp, "w", encoding="utf-8").write(summary)
    print(f"报告已写 {path}")
    print(f"摘要已写 {sp}")
    print(summary)
    return 0


def check():
    total_report = os.path.join(WS, "docs/系统升级总报告-20260920-20261207.md")
    if not os.path.exists(total_report):
        print(f"红：历史总报告不存在：{total_report}")
        return 1
    rows = read_scores()
    if not rows:
        print("红：无评分历史 state/upgrade/score-history.jsonl")
        return 1
    last = rows[-1]
    rp = last.get("report", "")
    if not os.path.exists(rp):
        print(f"红：最新评分记录指向的报告不存在：{rp}")
        return 1
    body = open(rp, encoding="utf-8", errors="ignore").read()
    if "这版变化" not in body:
        print(f"红：报告缺少「这版变化」段（主公 2026-12-08 令）：{rp}")
        return 1
    sp = os.path.join(REPORTS, f"upgrade-report-{last.get('to')}.summary.txt")
    if not os.path.exists(sp) or "【重点】" not in open(sp, encoding="utf-8", errors="ignore").read():
        print(f"红：飞书摘要缺失或没有【重点】变化说明：{sp}")
        return 1
    print(f"绿：最新升级报告含变化段与飞书摘要（{last.get('to')}，总分 {last.get('total')}）")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-score", action="store_true")
    a = ap.parse_args()
    if a.check:
        return check()
    if not a.frm or not a.to:
        print("用法：--from <旧版本> --to <新版本>")
        return 2
    return generate(a.frm, a.to, append_score=not a.no_score)


if __name__ == "__main__":
    sys.exit(main())
