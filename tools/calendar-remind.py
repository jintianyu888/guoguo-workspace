#!/usr/bin/env python3
"""calendar-remind.py —— 日程提醒引擎 v2（2026-12-13 建，零 token）

读 events.db 唯一经 tools/calctl.py list --json，不直连库。
规则：source_ref 里带 remind=d1,d2,...（距到期还剩几天时提醒）。
  - d>0：当日 20:00 起（含补发到当天结束）推一条
  - d==0：当天开始前 60 分钟推一条；若开始时间早于 07:30，则 07:30 补
状态：state/calendar/remind-sent.jsonl 记 <id>:<kind>:<日期>，同一事只发一次
日志：state/calendar/remind.log；发送失败落 state/work/notify-fail.log（notify.sh 自己写）

用法：
  python3 tools/calendar-remind.py            # 正常（timer 每15分钟）
  python3 tools/calendar-remind.py --dry-run
  python3 tools/calendar-remind.py --now "2026-12-14 20:05" --dry-run
"""
import argparse, datetime as dt, json, os, re, subprocess, sys

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALCTL = os.path.join(W, "tools", "calctl.py")
NOTIFY = os.path.join(W, "tools", "notify.sh")
STATE = os.path.join(W, "state", "calendar", "remind-sent.jsonl")
LOGF = os.path.join(W, "state", "calendar", "remind.log")
EVE_AT = dt.time(20, 0)      # 提前提醒的发送起点
MORNING = dt.time(7, 30)     # 当天提醒最早发送时间
LEAD = dt.timedelta(minutes=60)


def log(msg):
    line = "%s %s" % (dt.datetime.now().strftime("%F %T"), msg)
    os.makedirs(os.path.dirname(LOGF), exist_ok=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def load_sent():
    keys = set()
    if not os.path.exists(STATE):
        return keys
    with open(STATE, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                keys.add(json.loads(ln)["key"])
            except Exception:
                continue
    return keys


def mark_sent(rows):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "a", encoding="utf-8") as f:
        for key, eid in rows:
            f.write(json.dumps({"key": key, "id": eid,
                                "at": dt.datetime.now().isoformat(timespec="seconds")},
                               ensure_ascii=False) + "\n")


def list_events(today):
    argv = [sys.executable, CALCTL, "list", "--json",
            "--since", (today - dt.timedelta(days=4010)).isoformat(),
            "--until", (today + dt.timedelta(days=4010)).isoformat()]
    out = subprocess.run(argv, capture_output=True, text=True, timeout=90)
    if out.returncode != 0:
        raise SystemExit("calctl list 失败: " + (out.stderr or out.stdout))
    return json.loads(out.stdout or "[]")


def remind_days(source_ref):
    m = re.search(r"remind=([0-9,]+)", source_ref or "")
    if not m:
        return []
    out = []
    for x in m.group(1).split(","):
        if x.strip().isdigit():
            out.append(int(x))
    return sorted(set(out))


def parse_start(e):
    raw = (e.get("ts_start") or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def when_text(delta, start):
    hm = start.strftime("%H:%M") if start.hour or start.minute else ""
    if delta == 0:
        return ("今天 %s" % hm).strip()
    if delta == 1:
        return ("明天 %s" % hm).strip()
    return "还有 %d 天（%s%s）" % (delta, start.strftime("%Y-%m-%d"), (" " + hm) if hm else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", help='模拟当前时间 "YYYY-MM-DD HH:MM"')
    a = ap.parse_args()

    now = dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else dt.datetime.now()
    today = now.date()
    sent = load_sent()
    events = list_events(today)

    due = []
    for e in events:
        if e.get("status") != "active":
            continue
        days = remind_days(e.get("source_ref", ""))
        start = parse_start(e)
        if not days or start is None:
            continue
        delta = (start.date() - today).days
        if delta not in days:
            continue
        if delta == 0:
            fire_at = start - LEAD
            if fire_at.time() < MORNING:
                fire_at = dt.datetime.combine(start.date(), MORNING)
            if now < fire_at or now > start + dt.timedelta(hours=2):
                continue
            kind = "D0"
        else:
            fire_at = dt.datetime.combine(today, EVE_AT)
            if now < fire_at:
                continue
            kind = "D%d" % delta
        key = "%s:%s:%s" % (e["id"], kind, start.date().isoformat())
        if key in sent:
            continue
        due.append((key, e, delta, start))

    if not due:
        log("无到期提醒（%s %s）" % (now.strftime("%F"), now.strftime("%H:%M")))
        return 0

    due.sort(key=lambda x: x[3])
    lines = ["⏰ 日程提醒（%s）" % today.isoformat()]
    for _, e, delta, start in due:
        head = when_text(delta, start)
        who = (" ｜ " + e["owner"]) if e.get("owner") else ""
        place = (" ｜ @" + e["place"]) if e.get("place") else ""
        lines.append("· %s%s%s ｜ %s" % (head, who, place, e["title"]))
    text = "\n".join(lines)

    if a.dry_run:
        log("[dry-run] " + text.replace("\n", " / "))
        return 0

    # 2026-12-15 主公令：日程提醒从日程管家(calendar)账号发，不再借维护管家通道
    _env = dict(os.environ)
    _env.setdefault("NOTIFY_ACCOUNT", "calendar")
    _env.setdefault("NOTIFY_TARGET", "user:ou_3e52ae42b909ed837f04328ea592fe54")
    _env.setdefault("NOTIFY_FROM", "calendar")
    _env.setdefault("NOTIFY_BELONG", "calendar")
    r = subprocess.run(["bash", NOTIFY, text], capture_output=True, text=True, timeout=180, env=_env)
    ok = r.returncode == 0
    log("推送 %s rc=%d %s" % ("OK" if ok else "FAIL", r.returncode, text.replace("\n", " / ")))
    if not ok:
        log("stderr: " + (r.stderr or "")[:400])
        return 1
    mark_sent([(k, e["id"]) for k, e, _, _ in due])
    return 0


if __name__ == "__main__":
    sys.exit(main())
