#!/usr/bin/env python3
"""upgrade-history-report.py — 回溯 2026-09-20 至今的升级，生成逐次报告与总报告

用法:
  python3 tools/upgrade-history-report.py --init
  python3 tools/upgrade-history-report.py --overall
"""
import argparse
import json
import os

WS = "/home/j/.openclaw/workspace"
HIST = os.path.join(WS, "state/upgrade/score-history.jsonl")
OUT = os.path.join(WS, "state/reports/history")
TOTAL = os.path.join(WS, "docs/系统升级总报告-20260920-20261207.md")

EVENTS = [
    dict(date="2026-10-30", frm="2026.10.8", to="2026.10.9", result="ok", delta=0,
         attempts="1 次", duration="未采集",
         prep="11:52 全量备份 rc=0（64G）；预检通过",
         after="版本 10.9；11-03 自检仍在 10.9 运行",
         changes="早期补丁线，记录少；未发现对主公的直接功能影响",
         evidence="state/work/pre-upgrade-backup.log；state/work/console-selftest.log"),
    dict(date="2026-11-03", frm="2026.10.9", to="2026.10.10", result="ok", delta=1,
         attempts="1 次（systemd 托管重跑）", duration="约 30 分钟",
         prep="19:42 预升级备份开始；插件批量更新",
         after="插件更新到 10.10；22:00 后检查",
         changes="插件与稳定性补丁；为进入 11.x 做准备",
         evidence="state/work/pre-upgrade-backup.log；state/work/upgrade-20261103/post-check-20261103-2200.md"),
    dict(date="2026-11-06", frm="2026.10.10", to="2026.11.1", result="ok", delta=1,
         attempts="11-05 晚至少 5 次失败/回滚；11-06 12:16 再失败；20:55 已在 11.1",
         duration="跨 2 天",
         prep="每次均做四库快照；磁盘 650G 左右",
         after="最终健康 200；进入 11.x",
         changes="11.x 功能跃迁（多 agent、插件、调度增强），但安装链极不稳，多次回滚",
         evidence="state/work/upgrade-console.log；state/work/upgrade-panel.log"),
    dict(date="2026-11-09", frm="2026.11.1", to="2026.11.2", result="ok", delta=0,
         attempts="18:52、19:13、19:18、19:23、19:28 多次尝试", duration="约 37 分钟",
         prep="每次四库快照 quick_check=ok；健康 200",
         after="最终 11.2；post-upgrade 5 份记录均 PASS",
         changes="修复 11.1 的安装/升级链问题；过程反复，净收益有限",
         evidence="state/work/upgrade-panel.log；post-upgrade-20261109-*.md"),
    dict(date="2026-11-11", frm="2026.11.2", to="2026.11.3", result="ok", delta=1,
         attempts="1 次", duration="18:25 开始，18:26 安装完成",
         prep="预检通过；快照完成",
         after="health 200；版本 11.3",
         changes="稳定版；升级一次成功，作为后续 11.x 基线",
         evidence="state/work/evening-upgrade.log；post-upgrade-20261111-182718.md"),
    dict(date="2026-11-21", frm="2026.11.3", to="2026.11.6", result="ok", delta=0,
         attempts="19:52、20:16、20:21 三次回滚（cron/agents=0）；20:42 第四次成功",
         duration="约 50 分钟",
         prep="备份复用 11-20 全量（127.9G，校验通过）；预检通过",
         after="20:48 版本 11.6，agents/cron 恢复",
         changes="11.6 功能增强，但 agent/cron 加载为 0 的回归导致三次回滚和约 43 分钟停机；最终成功",
         evidence="state/work/upgrade-ledger.jsonl；post-upgrade-20261121-204839.md"),
    dict(date="2026-11-25", frm="2026.11.6", to="2026.11.9", result="ok", delta=2,
         attempts="1 次", duration="13:07 开始，13:08 安装完成",
         prep="预检通过；快照完成",
         after="health 200；agents 39 / cron 正常",
         changes="修复升级闸门 tail/head 解析错误；升级一次成功，稳定性明显提升",
         evidence="state/log/worklog.jsonl（11-25 13:20）；post-upgrade-20261125-131338.md"),
    dict(date="2026-11-26", frm="2026.11.9", to="2026.11.10", result="ok", delta=1,
         attempts="1 次", duration="08:01 开始，08:02 安装完成",
         prep="08:00 窗口体检通过；快照完成",
         after="health 200；版本 11.10",
         changes="补丁线；一次成功，无感",
         evidence="state/work/restart-window.log；post-upgrade-20261126-080805.md"),
    dict(date="2026-11-29", frm="2026.11.10", to="2026.11.12", result="ok", delta=2,
         attempts="1 次（跳版，含 11.11）", duration="22:40 开始，22:41 安装完成",
         prep="备份出归档且 rc=0 后自动执行",
         after="health 200；GATE_PASS；agents 39 / cron 100；reentry 0",
         changes="备份完整性校验不占读事务；cron 上报真实结果；长会话不丢请求；崩溃恢复增强",
         evidence="docs/版本升级适配台账.md；post-upgrade-20261129-225050.md"),
    dict(date="2026-12-04", frm="2026.11.12", to="2026.12.2", result="ok", delta=2,
         attempts="1 次", duration="13:09 开始，13:10 安装完成",
         prep="预检通过；四库快照",
         after="health 200；进入 12.x；补做变更简报机制",
         changes="进入 12.x；新增升级变更简报与影响清单；多项稳定性修复",
         evidence="state/work/upgrade-panel.log；state/reports/upgrade-notes-2026.12.2.md"),
    dict(date="2026-12-06", frm="2026.12.2", to="2026.12.3", result="fail", delta=-2,
         attempts="1 次，安装成功但回滚", duration="07:54 开始，07:58 回滚完成",
         prep="备份完整性 PASS（131G，5 小时）；体检 PASS 19/WARN 1/FAIL 0",
         after="cron 清单解析成 0 / 0，触发回滚；版本退回 12.2，health 200",
         changes="安装本身成功，但升级后清单校验脚本解析 bug 导致误判 cron=0，自动回滚；未造成数据损失",
         evidence="state/work/upgrade-sunday-override.log；state/work/upgrade-panel.log"),
    dict(date="2026-12-07", frm="2026.12.2", to="2026.12.3", result="ok", delta=5,
         attempts="1 次（修复后重试）", duration="08:02 开始，08:19 结束（17 分 07 秒）",
         prep="磁盘 459G；预检通过；四库快照；备份完整性 PASS（134G，5 小时）",
         after="health 200；13 项体检 PASS；agents 39 / cron 103 / 插件 95；版本对账 ok；RSS 5370MB",
         changes="模型卡住自动换备用、限流不重复执行；Stop 只停当前回合、排队消息不丢；长会话/重开恢复；飞书话题固定同一会话；插件安装需审批；Windows 升级/重装自恢复",
         evidence="state/reports/upgrade-report-2026.12.3-20261207-183651.md；state/work/post-upgrade-20261207-080914.md"),
]


def total_rows():
    rows = []
    total = 100
    # 只写历史到 12-06；12-07 成功由 upgrade-report.py 在升级时追加，避免重复计分
    for e in EVENTS[:-1]:
        total += e["delta"]
        rep = os.path.join(OUT, f"upgrade-report-{e['date']}-{e['to']}.md")
        row = dict(ts=e["date"] + " 00:00")
        row.update({k: e[k] for k in ("frm", "to", "result", "delta", "attempts", "duration", "prep", "after", "changes", "evidence")})
        row.update(health_score=100 if e["result"] == "ok" else 90,
                   version_impact=e["delta"], total=total, delta_baseline=total - 100,
                   delta_last=e["delta"], estimated=True, report=rep,
                   note="回溯评估（非当时实测）")
        rows.append(row)
    return rows


def write_scores():
    rows = total_rows()
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    with open(HIST, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def write_per():
    os.makedirs(OUT, exist_ok=True)
    for e in EVENTS:
        path = os.path.join(OUT, f"upgrade-report-{e['date']}-{e['to']}.md")
        after = e["after"].replace("\n", " / ")
        prep = e["prep"].replace("\n", " / ")
        changes = e["changes"].replace("\n", " / ")
        md = [f"# 升级报告 — {e['date']}｜{e['frm']} → {e['to']}", "",
              f"结果：{e['result']}｜尝试：{e['attempts']}｜耗时：{e['duration']}", "",
              "## 升级前准备", "", f"- {prep}", "",
              "## 升级后检查", "", f"- {after}", "",
              "## 对主公重要的变化", "", f"- {changes}", "",
              "## 评分变化", "",
              f"- 本次影响：{e['delta']:+d}（回溯评估，非当时实测）",
              "- 说明：分数以第一次使用 100 为基准，按历次升级影响累计。", "",
              "## 证据来源", "", f"- {e['evidence']}", "",
              "> 回溯限制：早期升级缺完整指标，本报告只写日志里能查到的事实；查不到的一律标未采集，不编造。", ""]
        open(path, "w", encoding="utf-8").write("\n".join(md))


def read_rows():
    if not os.path.exists(HIST):
        return []
    return [json.loads(x) for x in open(HIST, encoding="utf-8") if x.strip()]


def write_overall():
    rows = read_rows()
    final = rows[-1] if rows else None
    md = ["# 系统升级总报告｜2026-09-20 → 2026-12-07", "",
          "> 口径：2026-09-20 第一次使用 = 100 分。每次升级按「对主公的实际影响」给 -5..+5 的版本影响分，"
          "系统总分 = 100 + 历次影响累计；可超过 100，表示优于第一天，也可跌破 100。", ""]
    if final:
        md += [f"**当前总分：{final['total']}（较第一天 {final['total'] - 100:+d}）**", ""]
    md += ["## 一、结论", "",
           "- 从第一次使用到现在，系统从「单机助手 + 手工升级」变成「多管家 + 定时调度 + 自动备份 + 可回滚升级」。",
           "- 最重要的进步：升级从经常失败回滚，变成有预检、快照、自动回滚、失败复盘和完整报告；备份与 cron 的真实性提高；长会话和飞书通道更稳。",
           "- 最大的代价：11.x 早期升级链反复失败；11-21 三次回滚造成约 43 分钟停机；12-06 因清单解析 bug 误回滚一次。这些都已变成规则或预检项。",
           "- 当前分数高于第一天，但不是「满分」：仍有明文密钥迁移、反复故障根治、B 机升级等待办。", "",
           "## 二、逐次升级与分数变化", ""]
    for i, r in enumerate(rows, 1):
        frm = r.get("frm") or r.get("from") or "?"
        attempts = r.get("attempts", "未采集")
        duration = r.get("duration", "未采集")
        changes = r.get("changes", "")
        state = "成功" if r.get("result") == "ok" else "失败回滚"
        md += [f"### {i}. {r['ts'][:10]}｜{frm} → {r['to']}｜{state}｜总分 {r['total']}（本次 {r['version_impact']:+d}）", "",
               f"- 尝试/耗时：{attempts}；{duration}",
               f"- 关键变化：{changes}", ""]
    md += ["## 三、分数轨迹", "",
           " → ".join(str(r["total"]) for r in rows), "",
           "## 四、对主公最重要的变化（按阶段）", "",
           "### 2026-10：能跑起来", "",
           "- 10.8 → 10.9 → 10.10：早期补丁线，重点是插件和稳定性；升级仍偏手工，记录少。", "",
           "### 2026-11 上半：进入 11.x，能力上来但升级很痛", "",
           "- 11.1/11.2/11.3：多 agent、插件、调度能力增强；但 11.1 安装链连续失败，11.2 也反复尝试。",
           "- 11.6：功能更强，但 agent/cron 加载为 0 的回归导致三次回滚、约 43 分钟停机。", "",
           "### 2026-11 下半：把升级本身修好", "",
           "- 11.9：修复升级闸门解析错误，升级一次成功。",
           "- 11.12：备份完整性不占读事务、cron 上报真实结果、长会话不丢请求、崩溃恢复。", "",
           "### 2026-12：稳定与体验", "",
           "- 12.2：进入 12.x，补上升级变更简报与影响清单。",
           "- 12.3：模型卡住自动换备用、限流不重复执行；Stop 只停当前回合、排队消息不丢；长会话/重开恢复；飞书话题固定同一会话；插件安装需审批；Windows 升级/重装自恢复。", "",
           "## 五、反复出现的问题与治理", "",
           "- 升级安装链失败：11.1/11.2 多次回滚 → 后来固定为预检 + 四库快照 + 自动回滚 + 失败台账。",
           "- 升级后清单误判：12-06 cron=0 / 0 误回滚 → 12-07 修复后成功；清单校验需防多行输出。",
           "- 备份链路超时/假成功：多次出现 → 改为复用 24h 内已验证全量、完整性校验、失败不入账。",
           "- 上下文与长会话：多次丢细节 → 夜间轮换 + 白天阈值轮换 + 长会话恢复。", "",
           "## 六、当前状态与待办", "",
           "- 当前版本：2026.12.3；健康分 H=100/100（12-07 实测）。",
           "- 待办：B 机升级到 12.3；明文密钥迁移；反复故障清单逐项根治；今晚 01:00 备份与 RSS 观察。", "",
           "## 七、证据与限制", "",
           "- 逐次报告：state/reports/history/upgrade-report-<日期>-<版本>.md",
           "- 评分历史：state/upgrade/score-history.jsonl（estimated=true 表示回溯评估）",
           "- 主要来源：upgrade-panel.log、upgrade-console.log、restart-window.log、post-upgrade-*.md、worklog、docs/版本升级适配台账.md",
           "- 限制：2026-09-20 至 2026-12-06 缺升级前后统一指标，分数为回溯评估，不是当时实测；查不到的数据标未采集，不编造。", ""]
    open(TOTAL, "w", encoding="utf-8").write("\n".join(md))
    return TOTAL


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--overall", action="store_true")
    a = ap.parse_args()
    if a.init:
        rows = write_scores()
        write_per()
        print(f"评分历史 {len(rows)} 条；逐次报告 {len(EVENTS)} 份")
    p = write_overall()
    print(f"总报告 {p}")


if __name__ == "__main__":
    main()
