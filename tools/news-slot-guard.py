#!/usr/bin/env python3
"""news-slot-guard.py v1.0 (2026-11-29) —— 新闻简报「档位漏跑」补发守卫（零 token）

背景：2026-11-27 19:20 档被静默跳过。根因是网关 session 归档卡住 >3 分钟、
事件循环/SQLite 被拖死，cron tick 没被派发，随后 19:23 网关强制重启；
该档不落 jobs.db、不产生任何失败记录，只能等 4 小时一次的 cron-catchup 兜底。

本脚本用 systemd 定时器（网关外）每 20 分钟检查今天应发档位：
  · 档位到点 25 分钟仍无 state/work/news-brief.log 对应记录、也没有 receipt
  · → 立刻调 tools/news-brief-push.sh 补发，并写 receipt + 明细日志

用法：python3 tools/news-slot-guard.py [--dry-run] [--log PATH] [--push-cmd CMD] [--grace-min 25]
退出码：0 正常（无需补发或补发成功）；3 补发失败；2 取不到档位定义但用了默认值
"""
import argparse, datetime as dt, json, os, re, subprocess, sys

W = "/home/j/.openclaw/workspace"
BRIEF_LOG = os.path.join(W, "state/work/news-brief.log")
RECEIPT = os.path.join(W, "state/work/news-slots.json")
GUARD_LOG = os.path.join(W, "state/work/news-slot-guard.log")
JOB_NAME = "新闻简报(脚本直跑)"
DEFAULT_HOURS = [8, 12, 19]


def say(msg):
    line = "%s %s" % (dt.datetime.now().strftime("%F %T"), msg)
    print(line)
    try:
        os.makedirs(os.path.dirname(GUARD_LOG), exist_ok=True)
        with open(GUARD_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def slot_hours():
    """从 openclaw cron list 里取本任务的 cron 表达式，解析出小时列表。"""
    bins = ["/home/j/.npm-global/bin/openclaw", "/home/j/.openclaw/tmp/agent-cli/openclaw"]
    for b in bins + ["openclaw"]:
        try:
            p = subprocess.run([b, "cron", "list", "--json"], capture_output=True,
                               text=True, timeout=60)
            data = json.loads(p.stdout or "{}")
            for j in data.get("jobs", []):
                if (j.get("name") or "").strip() == JOB_NAME:
                    expr = ((j.get("schedule") or {}).get("expr") or "").split()
                    if len(expr) == 5:
                        hs = []
                        for part in expr[1].split(","):
                            part = part.strip()
                            if "-" in part:
                                a, b2 = part.split("-", 1)
                                hs += list(range(int(a), int(b2) + 1))
                            elif part.isdigit():
                                hs.append(int(part))
                        if hs:
                            return sorted(set(hs)), expr[1]
        except Exception:
            continue
    return DEFAULT_HOURS, ",".join(str(h) for h in DEFAULT_HOURS)


def read_receipts():
    try:
        return json.load(open(RECEIPT, encoding="utf-8"))
    except Exception:
        return {}


def write_receipts(obj):
    os.makedirs(os.path.dirname(RECEIPT), exist_ok=True)
    tmp = RECEIPT + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, RECEIPT)


def delivered_hours(log_path, day):
    """当天 news-brief.log 里已经出现过的小时集合（\"== YYYY-MM-DD HH:... 开始\"）。"""
    got = set()
    try:
        with open(log_path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = re.match(r"== (\d{4}-\d{2}-\d{2}) (\d{2}):\d{2}:\d{2} 开始", line.strip())
                if m and m.group(1) == day:
                    got.add(int(m.group(2)))
    except FileNotFoundError:
        pass
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--log", default=BRIEF_LOG)
    ap.add_argument("--push-cmd", default="")
    ap.add_argument("--grace-min", type=int, default=25)
    ap.add_argument("--now", default="", help="测试用：HH:MM 覆盖当前时刻")
    a = ap.parse_args()

    now = dt.datetime.now()
    if a.now:
        hh, mm = a.now.split(":")
        now = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    day = now.strftime("%Y-%m-%d")

    hours, expr = slot_hours()
    got = delivered_hours(a.log, day)
    rec = read_receipts()
    rday = rec.get(day, {})

    todo = []
    for h in hours:
        slot = now.replace(hour=h, minute=20, second=0, microsecond=0)
        if now < slot + dt.timedelta(minutes=a.grace_min):
            continue  # 还没到补发时机
        if h in got or str(h) in rday:
            continue  # 已发
        todo.append(h)

    if not todo:
        say("OK 档位齐全（expr 小时=%s 已发=%s）" % (expr, sorted(got)))
        return 0

    say("⚠ 漏档：%s %s 档未发（应发时刻 %s:20）" % (day, todo, ",".join(str(x) for x in todo)))
    if a.dry_run:
        say("dry-run 不补发")
        return 0

    cmd = a.push_cmd or "bash %s/tools/news-brief-push.sh" % W
    rc = subprocess.run(["bash", "-c", cmd], timeout=300).returncode
    if rc != 0:
        say("✗ 补发失败 rc=%d" % rc)
        return 3
    for h in todo:
        rday[str(h)] = dt.datetime.now().strftime("%F %T")
    rec[day] = rday
    write_receipts(rec)
    say("✓ 已补发并记账 %s" % ",".join(str(x) for x in todo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
