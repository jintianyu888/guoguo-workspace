#!/usr/bin/env python3
"""calendar-remind.py —— 日程提醒引擎 v3（2026-12-13 建；2026-12-17 主公令改早中晚三次）

读 events.db 唯一经 tools/calctl.py list --json，不直连库。
规则：source_ref 里带 remind=d1,d2,...（距到期还剩几天时提醒）。
  - d>0：当日 20:00 起（含补发到当天结束）推一条预警
  - d==0：当天有重要安排 → 早 08:20（避重启窗）/ 中 12:00 / 晚 18:30 各推一条醒目提醒；晚提醒附明日预告
  - 当天提醒以「当前已到的最新时段」为准，错过不连发（只发一条）
状态：state/calendar/remind-sent.jsonl 记 <id>:<kind>:<日期>，同一事同一时段只发一次
日志：state/calendar/remind.log；发送失败落 state/work/notify-fail.log（notify.sh 自己写）

用法：
  python3 tools/calendar-remind.py            # 正常（timer 每15分钟）
  python3 tools/calendar-remind.py --dry-run
  python3 tools/calendar-remind.py --now "2026-12-14 20:05" --dry-run
"""
import argparse, datetime as dt, json, os, re, subprocess, sys, urllib.parse, urllib.request

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALCTL = os.path.join(W, "tools", "calctl.py")
NOTIFY = os.path.join(W, "tools", "notify.sh")
STATE = os.path.join(W, "state", "calendar", "remind-sent.jsonl")
LOGF = os.path.join(W, "state", "calendar", "remind.log")
EVE_AT = dt.time(20, 0)      # 提前提醒的发送起点
SLOTS = [("早", dt.time(8, 20)), ("中", dt.time(12, 0)), ("晚", dt.time(18, 30))]  # 早提醒避 08:00-08:15 网关重启窗（main 2026-12-18）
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


_WEATHER_CACHE = {}
_WZH = {"Clear": "晴", "Sunny": "晴", "Partly cloudy": "多云", "Partly Cloudy": "多云",
        "Cloudy": "多云", "Overcast": "阴", "Mist": "薄雾", "Fog": "雾",
        "Smoky haze": "烟霾", "Haze": "霾", "Light snow": "小雪", "Moderate snow": "中雪",
        "Heavy snow": "大雪", "Light rain": "小雨", "Patchy rain nearby": "局部零星小雨",
        "Light drizzle": "毛毛雨", "Moderate rain": "中雨", "Light freezing rain": "冻毛毛雨"}


def wdesc(s):
    s = (s or "").strip()
    return _WZH.get(s, s)


def weather_day(city, date):
    key = (city, date.isoformat())
    if key in _WEATHER_CACHE:
        return _WEATHER_CACHE[key]
    res = None
    try:
        url = "https://wttr.in/%s?format=j1&lang=zh" % urllib.parse.quote(city)
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            d = json.loads(resp.read().decode("utf-8", "replace"))
        for w in d.get("weather", []):
            if w.get("date") == date.isoformat():
                res = w
                break
    except Exception:
        res = None
    _WEATHER_CACHE[key] = res
    return res


def dest_city(e):
    place = e.get("place") or ""
    if "→" not in place:
        return None
    right = place.split("→")[-1].split("（")[0].strip()
    right = re.sub(r"(站|机场|火车站)$", "", right)
    if len(right) > 2 and right[-1] in "北南东西":
        right = right[:-1]
    return right or None


def weather_lines(items, today):
    out = []
    w = weather_day("大连", today)
    if w:
        out.append("🌤 天气｜大连：%s，%s~%s℃" % (
            wdesc((w.get("hourly") or [{}])[0].get("weatherDesc", [{}])[0].get("value", "—")),
            w.get("mintempC", "?"), w.get("maxtempC", "?")))
    seen = set()
    for _, start, e in items:
        dest = dest_city(e)
        if not dest or dest in seen or dest == "大连":
            continue
        seen.add(dest)
        end = parse_end(e) or start
        w = weather_day(dest, end.date())
        if not w:
            continue
        hh = end.hour
        best = None
        for h in w.get("hourly", []):
            try:
                t = int(h.get("time", "0")) // 100
            except Exception:
                continue
            if best is None or abs(t - hh) < abs(best[0] - hh):
                best = (t, h)
        if best:
            h = best[1]
            desc = wdesc((h.get("weatherDesc") or [{}])[0].get("value", "—"))
            hm = end.strftime("%H:%M")
            try:
                fl = int(h.get("FeelsLikeC", "0"))
            except Exception:
                fl = 0
            try:
                cr = int(h.get("chanceofrain", "0"))
            except Exception:
                cr = 0
            adv = ""
            if fl <= -10:
                adv = "，很冷注意保暖"
            elif cr >= 50:
                adv = "，降水概率高记得带伞"
            out.append("🌤 目的地｜%s（%s 落地）：%s，%s~%s℃，体感 %s℃，降水 %s%%%s" % (
                dest, hm, desc, w.get("mintempC", "?"), w.get("maxtempC", "?"),
                h.get("FeelsLikeC", "?"), h.get("chanceofrain", "?"), adv))
        else:
            out.append("🌤 目的地｜%s（%s）：%s~%s℃" % (
                dest, end.strftime("%m-%d"), w.get("mintempC", "?"), w.get("maxtempC", "?")))
    return out


DEFAULT_TIPS = {
    "travel": "带身份证；提前 30–45 分钟到站，核对车次、车厢和检票口",
    "checkup": "带医保卡/身份证、既往检查报告和正在吃的药清单；确认是否需空腹",
    "appointment": "带身份证件、预约凭证和既往资料；提前 10–15 分钟到",
}


def conflict_warnings(items):
    out = []
    for i in range(len(items)):
        s1 = items[i][1]
        e1 = parse_end(items[i][2]) or s1
        for j in range(i + 1, len(items)):
            s2 = items[j][1]
            e2 = parse_end(items[j][2]) or s2
            if s1 < e2 and s2 < e1:
                out.append("⚠️ 时间冲突：%s 与 %s 重叠" % (items[i][2]["title"], items[j][2]["title"]))
    return out


def is_travel(e):
    return e.get("kind") == "travel" or "→" in (e.get("place") or "")


def event_line(now, e, start):
    end = parse_end(e) or start
    if is_travel(e):
        rng = "%s 开→%s 到" % (start.strftime("%H:%M"), end.strftime("%H:%M"))
    else:
        rng = start.strftime("%H:%M")
        if end.date() == start.date() and (end.hour or end.minute):
            rng += "-" + end.strftime("%H:%M")
    if now < start:
        st = "未开始"
        mins = (start - now).total_seconds() / 60
        mark = "🔴" if mins <= 60 else ("🟠" if mins <= 180 else "🟢")
    elif now <= end:
        st = "进行中"
        mark = "🔴"
    else:
        st = "已完成"
        mark = "✅"
    who = ("👤 " + e["owner"]) if e.get("owner") else ""
    place = (" ｜ 📍 " + e["place"]) if e.get("place") else ""
    out = "%s 时间：%s（%s）\n📌 %s\n   %s%s" % (mark, rng, st, e["title"], who, place)
    extras = []
    for part in (e.get("source_ref") or "").split(";"):
        p = part.strip()
        if not p or p.startswith("remind=") or p.startswith("prep=") or p in ("飞书截图", "飞书") or p.startswith("每周") or p.startswith("每月"):
            continue
        if re.fullmatch(r"[a-z0-9-]+", p):
            continue
        extras.append(p)
    if extras:
        out += "\n   🔎 " + "；".join(extras)
    m = re.search(r"(?:^|;)prep=([^;]+)", e.get("source_ref") or "")
    prep = [x.strip() for x in m.group(1).split("|") if x.strip()] if m else []
    if prep:
        out += "\n   💡 " + "；".join(prep)
    elif e.get("kind") in DEFAULT_TIPS:
        out += "\n   💡 " + DEFAULT_TIPS[e["kind"]]
    return out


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
            mkey = "%s:D%d:%s" % (e["id"], delta, start.date().isoformat())
            if now >= fire_at and mkey not in sent:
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
        pending = [x for x in slot_due if now <= (parse_end(x[2]) or x[1])]
        done = [x for x in slot_due if now > (parse_end(x[2]) or x[1])]
        pending.sort(key=lambda x: x[1])
        done.sort(key=lambda x: x[1])
        for _, start, e in pending:
            lines.append(event_line(now, e, start))
            lines.append("━━━━━━━━━━━━━━")
        cw = conflict_warnings(pending)
        if cw:
            lines.extend(cw)
        wl = weather_lines(pending, today)
        if wl:
            lines.extend(wl)
            lines.append("━━━━━━━━━━━━━━")
        if not pending:
            lines.append("✅ 今天的重要安排都已完成。")
        if done:
            lines.append("✅ 已完成（%d 项，按时间排）" % len(done))
            lines.append("━━━━━━━━━━━━━━")
            for _, start, e in done:
                lines.append(event_line(now, e, start))
                lines.append("━━━━━━━━━━━━━━")
        if slot == "中" and pending:
            lines.append("⏰ 还有 %d 项待办，别错过时间。" % len(pending))
        elif slot == "中":
            pass
        elif slot == "晚":
            lines.append("🌙 今天辛苦了，确认一下今天的安排都办完了。")
            if tomorrow_items:
                lines.append("")
                lines.append("📅 明日预告（%s）：" % day_label(today + dt.timedelta(days=1)))
                for start, e in tomorrow_items:
                    hm = start.strftime("%H:%M")
                    if is_travel(e):
                        hm += " 开→%s 到" % (parse_end(e) or start).strftime("%H:%M")
                    who = (" ｜ " + e["owner"]) if e.get("owner") else ""
                    lines.append("· %s %s%s ｜ %s" % (day_label(start.date())[5:], hm, who, e["title"]))
                if tomorrow_items and tomorrow_items[0][0].hour < 7:
                    lines.append("🌙 明早 %s 就要出发，今晚备好证件和行李、早点休息。" % tomorrow_items[0][0].strftime("%H:%M"))
        else:
            lines.append("⏰ 现在 %s，请提前安排，别错过。" % now.strftime("%H:%M"))
        messages.append("\n".join(lines))
        rows += [(k, e["id"]) for k, _, e in slot_due]

    if due_multi:
        due_multi.sort(key=lambda x: x[2])
        lines = ["📣 日程预警（%s）" % day_label(today), "━━━━━━━━━━━━━━"]
        for e, delta, start in due_multi:
            head = when_text(delta, start)
            if is_travel(e):
                head += " 开→%s 到" % (parse_end(e) or start).strftime("%H:%M")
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
    _env.setdefault("NOTIFY_NOFLUSH", "1")    # 2026-12-17 主公令：日程提醒不夹带别人的积压补发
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
