#!/usr/bin/env python3
"""calendar-remind.py —— 日程提醒引擎 v3（2026-12-13 建；2026-12-17 主公令改早中晚三次）

读 events.db 唯一经 tools/calctl.py list --json，不直连库。
规则：source_ref 里带 remind=d1,d2,...（距到期还剩几天时提醒）。
  - d>0：当日 20:00 起（含补发到当天结束）推一条预警
  - d==0：当天有重要安排 → 早 07:30 / 中 12:00 / 晚 18:30 各推一条醒目提醒；晚提醒附明日预告
  - 当天提醒以「当前已到的最新时段」为准，错过不连发（只发一条）
状态：state/calendar/remind-sent.jsonl 记 <id>:<kind>:<日期>，同一事同一时段只发一次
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
SLOTS = [("早", dt.time(7, 30)), ("中", dt.time(12, 0)), ("晚", dt.time(18, 30))]
WD = "一二三四五六日"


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


def parse_end(e):
    raw = (e.get("ts_end") or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def cur_slot(now):
    name = None
    for n, t in SLOTS:
        if now.time() >= t:
            name = n
    return name


def when_text(delta, start):
    hm = start.strftime("%H:%M") if start.hour or start.minute else ""
    if delta == 0:
        return ("今天 %s" % hm).strip()
    if delta == 1:
        return ("明天 %s" % hm).strip()
    return "还有 %d 天（%s%s）" % (delta, start.strftime("%Y-%m-%d"), (" " + hm) if hm else "")


def day_label(d):
    return "%d-%02d-%02d 周%s" % (d.year, d.month, d.day, WD[d.weekday()])


def event_line(now, e, start):
    end = parse_end(e) or start
    rng = start.strftime("%H:%M")
    if end.date() == start.date() and (end.hour or end.minute):
        rng += "-" + end.strftime("%H:%M")
    if now < start:
        st = "未开始"
    elif now <= end:
        st = "进行中"
    else:
        st = "已结束"
    who = ("👤 " + e["owner"]) if e.get("owner") else ""
    place = (" ｜ 📍 " + e["place"]) if e.get("place") else ""
    return "📌 %s ｜ %s（%s）\n   %s%s" % (rng, e["title"], st, who, place)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", help='模拟当前时间 "YYYY-MM-DD HH:MM"')
    a = ap.parse_args()

    now = dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else dt.datetime.now()
    today = now.date()
    sent = load_sent()
    events = list_events(today)

    # 分类：今天有 remind=0 的 = 今日重要安排；其他按提前天数
    today_items = []
    due_multi = []
    tomorrow_items = []
    for e in events:
        if e.get("status") != "active":
            continue
        days = remind_days(e.get("source_ref", ""))
        start = parse_start(e)
        if not days or start is None:
            continue
        delta = (start.date() - today).days
        if delta == 1:
            tomorrow_items.append((start, e))
        if delta == 0 and 0 in days:
            today_items.append((start, e))
            continue
        if delta in days and delta > 0:
            fire_at = dt.datetime.combine(today, EVE_AT)
            if now >= fire_at:
                due_multi.append((e, delta, start))

    today_items.sort(key=lambda x: x[0])
    tomorrow_items.sort(key=lambda x: x[0])

    slot = cur_slot(now)
    slot_due = []
    if slot and today_items:
        for start, e in today_items:
            key = "%s:D0:%s:%s" % (e["id"], slot, today.isoformat())
            if key not in sent:
                slot_due.append((key, start, e))

    if not slot_due and not due_multi:
        log("无到期提醒（%s %s）" % (now.strftime("%F"), now.strftime("%H:%M")))
        return 0

    messages = []
    rows = []

    if slot_due:
        head = "🔔🔔【今日重要安排 · %s提醒】%s" % (slot, day_label(today))
        lines = [head, "━━━━━━━━━━━━━━"]
        for _, start, e in slot_due:
            lines.append(event_line(now, e, start))
            lines.append("━━━━━━━━━━━━━━")
        if slot == "中":
            todo = [x for x in slot_due if now <= (parse_end(x[2]) or x[1])]
            lines.append("⏰ 还有 %d 项待办，别错过时间。" % len(todo) if todo else "✅ 上午的安排都已完成。")
        elif slot == "晚":
            lines.append("🌙 今天辛苦了，确认一下今天的安排都办完了。")
            if tomorrow_items:
                lines.append("")
                lines.append("📅 明日预告（%s）：" % day_label(today + dt.timedelta(days=1)))
                for start, e in tomorrow_items:
                    hm = start.strftime("%H:%M")
                    who = (" ｜ " + e["owner"]) if e.get("owner") else ""
                    lines.append("· %s %s%s ｜ %s" % (day_label(start.date())[5:], hm, who, e["title"]))
        else:
            lines.append("⏰ 现在 %s，请提前安排，别错过。" % now.strftime("%H:%M"))
        messages.append("\n".join(lines))
        rows += [(k, e["id"]) for k, _, e in slot_due]

    if due_multi:
        due_multi.sort(key=lambda x: x[2])
        lines = ["📣 日程预警（%s）" % day_label(today), "━━━━━━━━━━━━━━"]
        for e, delta, start in due_multi:
            head = when_text(delta, start)
            who = (" ｜ " + e["owner"]) if e.get("owner") else ""
            place = (" ｜ @" + e["place"]) if e.get("place") else ""
            lines.append("📌 %s%s%s ｜ %s" % (head, who, place, e["title"]))
            lines.append("   （提前 %d 天提醒）" % delta)
        messages.append("\n".join(lines))
        rows += [("%s:D%d:%s" % (e["id"], delta, start.date().isoformat()), e["id"]) for e, delta, start in due_multi]

    text = "\n\n".join(messages)

    if a.dry_run:
        log("[dry-run] " + text.replace("\n", " / "))
        return 0

    # 2026-12-15 主公令：日程提醒从日程管家(calendar)账号发，不再借维护管家通道
    _env = dict(os.environ)
    _env.setdefault("NOTIFY_IMPORTANT", "1")  # 2026-12-17 主公令：日程提醒固定 important，不被静音/限额吞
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
    mark_sent(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
