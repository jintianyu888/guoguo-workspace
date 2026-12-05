#!/usr/bin/env python3
"""列出「备份相关」且 lastRunStatus 为 error/failed 的自动化任务。
2026-10-24 新建：health-alert.sh 原来用 grep+awk 解析人读表格，
把「备份管家闹钟」行的第 4 列（cron）当成任务名，误报「备份任务失败：cron」。
现在改用 --json 结构化解析，只认真实失败状态。
输出：空格分隔的 name(status)；无失败则输出空。

2026-12-05 v2（告警双审修正 06:05 轮；评审=advice-ask glm-5.4「需修改」后按意见落地；
评审池 3 家死=minimax402/qianwen403/zhipu网关超时，30 天内第 3 次，见 docs/反复故障清单-20261204.md）：
陈旧 error 压制——「每日全量备份归档」(cron 1-5) /「周末全量备份归档」(cron 0,6) 的归档链，
run34 手动补跑或顶班成功后，自动化 lastRunStatus 仍持旧 error，要等下个触发窗才刷新，
巡检期间连续误报（12-05 01:33/02:53 实证）。
规则：backups.db 真源（tools/backup-ledger.py runs，脚本 run-start/run-end 自记）最新
「已完成」运行 ok 且结束 ≤FRESH_HOURS → 仅对 SUPPRESS_KEYS 名单内任务压制；
pkgs-backup 等非归档链任务不压制（评审①-3 任务粒度收窄）。
fail-open：真源超时(10s)/非零退出/解析失败 → 一律不压制（宁可多报不漏报）。
窗口依据：归档链每晚一班，最长合法完成间隔 24h，26h 留在途余量（评审①-1：
run-end 未写则最旧 ok 超 26h 即恢复告警，吞故障上限≈2h）；真失败由 run-end fail
即时恢复告警，窗口不掩盖真实故障。
"""
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

KEYS = ("backup", "备份")
BAD = ("error", "failed", "failure", "crash")
# 只压制归档全量链任务（其运行记录写入 backups.db）；其余备份类任务不受压制影响
SUPPRESS_KEYS = ("全量备份归档",)
WS = "/home/j/.openclaw/workspace"
FRESH_HOURS = 26  # 每晚一班最长合法间隔 24h + 在途余量；调班次时同步改这里
SUPPRESS_LOG = Path(WS) / "state/work/backup-failed-jobs-suppress.log"


def fetch_automation_failures():
    """返回失败清单；OpenClaw 状态读不到时返回 None（按原行为输出空，绝不误报）。"""
    try:
        raw = subprocess.run(
            ["openclaw", "automations", "list", "--all", "--json"],
            capture_output=True, text=True, timeout=90,
        ).stdout
        data = json.loads(raw)
    except Exception as exc:
        sys.stderr.write("backup-failed-jobs: %s\n" % exc)
        return None
    out = []
    for job in data.get("jobs", []):
        name = job.get("name") or ""
        if not any(k in name.lower() for k in KEYS):
            continue
        # 只报启用中的任务：停用的一次性/历史任务错误不是当前故障
        if not job.get("enabled"):
            continue
        state = job.get("state") or {}
        status = str(state.get("lastRunStatus") or state.get("lastStatus") or "")
        if status.lower() in BAD:
            out.append("%s(%s)" % (name, status))
    return out


def parse_rows(text):
    """解析 backup-ledger.py runs 的文本输出 → [(run_id, status, end_str)] 新在前。"""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        cols = [c.strip() for c in line.split("|")]
        if len(cols) < 6 or not cols[0].isdigit():
            continue  # 跳过表头/累计行/垃圾行
        rows.append((cols[0], cols[5], cols[3]))
    return rows


def fetch_rows():
    """真源行；不可得（超时10s/非零退出/异常）返回 None → 上层 fail-open。"""
    try:
        proc = subprocess.run(
            ["python3", "tools/backup-ledger.py", "runs", "-n", "5"],
            capture_output=True, text=True, timeout=10,  # 评审②-2：显式 10s
            cwd=WS,
        )
    except Exception as exc:
        sys.stderr.write("backup-failed-jobs ledger: %s\n" % exc)
        return None
    if proc.returncode != 0:  # 评审②-5：非零退出 fail-open
        sys.stderr.write("backup-failed-jobs ledger rc=%s\n" % proc.returncode)
        return None
    return parse_rows(proc.stdout)


def fresh_from_rows(rows, now):
    """rows 新在前 → (fresh: bool, detail: str)。未完成态跳过看更早一条。"""
    for row in rows:
        if not (isinstance(row, tuple) and len(row) == 3):
            continue  # 防御：畸形行直接跳过
        run_id, status, end = row
        if status not in ("ok", "fail", "interrupted"):
            continue  # running 等未完成态不参与判定（评审①-1）
        if status != "ok":
            return False, "newest_completed=%s(%s)" % (run_id, status)
        try:
            age = now - datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return False, "bad_end=%s" % end
        ok = age <= timedelta(hours=FRESH_HOURS)
        return ok, "run=%s age_h=%.2f" % (run_id, age.total_seconds() / 3600.0)
    return False, "no_completed_rows"


def main() -> int:
    failures = fetch_automation_failures()
    if failures is None:
        print("", end="")
        return 0
    rows = fetch_rows()
    fresh, detail = (False, "ledger_unavailable") if rows is None else fresh_from_rows(rows, datetime.now())
    out = []
    for item in failures:
        name = item.rsplit("(", 1)[0]
        if fresh and any(k in name for k in SUPPRESS_KEYS):
            if not out and detail != "ledger_unavailable":  # 评审②-1：压制落审计日志
                SUPPRESS_LOG.parent.mkdir(parents=True, exist_ok=True)
                with SUPPRESS_LOG.open("a") as fh:
                    fh.write("%s suppress %s | %s\n" % (datetime.now().strftime("%F %T"), item, detail))
            continue
        out.append(item)
    print(" ".join(out[:5]))
    return 0


def _self_test() -> int:
    """评审②-4/④：合成注入边界用例，不碰真库。全过 rc=0。"""
    now = datetime(2026, 12, 5, 6, 20, 0)
    def rows_ok(age_h):
        end = now - timedelta(hours=age_h)
        return [("35", "ok", end.strftime("%Y-%m-%d %H:%M:%S"))]
    cases = [
        ("ok_25h_suppress", rows_ok(25), True),
        ("ok_25h59m_suppress", rows_ok(25.983), True),
        ("ok_26h01m_alert", rows_ok(26.017), False),
        ("fail_newest_alert", [("35", "fail", (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"))], False),
        ("interrupted_alert", [("35", "interrupted", (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"))], False),
        ("running_skip_fresh_ok", [("36", "running", ""), ("35", "ok", (now - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"))], True),
        ("running_skip_stale_ok", [("36", "running", ""), ("35", "ok", (now - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S"))], False),
        ("garbage_fail_open", parse_rows("累计 35 次运行\nnot a row\n12 | x | bad"), False),
        ("empty_fail_open", [], False),
    ]
    bad = 0
    for label, rows, expect in cases:
        got, detail = fresh_from_rows(rows, now)
        if got is not expect:
            print("SELFTEST FAIL %s got=%s expect=%s detail=%s" % (label, got, expect, detail))
            bad += 1
    # parse_rows 对真实格式抽样
    sample = "35 | nightly | 2026-12-05 01:00:00 | 2026-12-05 02:44:30 | 6270 | ok | 1 | rc=0\n累计 35 次运行，成功 16"
    pr = parse_rows(sample)
    if len(pr) != 1 or pr[0] != ("35", "ok", "2026-12-05 02:44:30"):
        print("SELFTEST FAIL parse_rows %r" % (pr,))
        bad += 1
    print("selftest: %d case(s), %d fail" % (len(cases) + 1, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
    sys.exit(main())
