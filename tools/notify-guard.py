#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notify-guard.py — 通知去抖/限流闸门（2026-12-11 主公令）

用法（由 notify.sh 内部调用，不给人直接用）：
  python3 tools/notify-guard.py --agent <id> --text "<正文>" [--level alert|normal|digest] [--target <t>]

判定：
  allow   放行
  dedup   同 agent 同指纹 6 小时内重复 → 丢弃
  mute    同 agent 10 分钟内 ≥3 条，或 30 分钟内 ≥6 条 → 静音该 agent 60 分钟，
          只回一条"静音通告"给主公，并把刷屏证据推给 main（果果）去处理根因
  quota   同 agent 当日 >20 条 → 静默丢弃并记录（不静音、不唤醒）；alert 级别不受限

输出：第一行 ACTION，其余为给调用方的说明；退出码 0 一律放行或静音都已处理。
"""
import argparse, hashlib, json, os, re, sys, time

BASE = os.environ.get("NOTIFY_GUARD_DIR") or os.path.expanduser("~/.openclaw/workspace/state/notify")
STATE = os.path.join(BASE, "guard.json")
BURSTS = os.path.join(BASE, "bursts.jsonl")

DEDUP_WINDOW = 6 * 3600          # 同指纹 6 小时
BURST_SHORT_N, BURST_SHORT_W = 3, 600    # 10 分钟 3 条
BURST_MID_N, BURST_MID_W = 6, 1800       # 30 分钟 6 条
MUTE_SECONDS = 3600
DAILY_CAP = 20

def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {"agents": {}}

def save(d):
    os.makedirs(BASE, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, STATE)

def fingerprint(text):
    t = re.sub(r"\d+", "#", text)
    t = re.sub(r"[0-9a-f]{8,}", "#", t)
    t = re.sub(r"\s+", "", t)
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:16]

def log_burst(rec):
    os.makedirs(BASE, exist_ok=True)
    with open(BURSTS, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", default=os.environ.get("OPENCLAW_AGENT_ID") or os.environ.get("OC_AGENT") or "unknown")
    ap.add_argument("--text", required=True)
    ap.add_argument("--level", default="normal")
    ap.add_argument("--target", default="")
    a = ap.parse_args()
    now = time.time()
    d = load()
    ag = d["agents"].setdefault(a.agent, {"events": [], "muted_until": 0, "day": "", "day_count": 0, "suppressed": 0})

    today = time.strftime("%Y-%m-%d")
    if ag.get("day") != today:
        ag["day"] = today
        ag["day_count"] = 0

    if ag.get("muted_until", 0) > now and a.level != "alert":
        ag["suppressed"] = ag.get("suppressed", 0) + 1
        save(d)
        print("mute")
        print("静音中，剩余 %d 分钟" % int((ag["muted_until"] - now) / 60))
        return 0

    ev = [e for e in ag["events"] if now - e[0] < DEDUP_WINDOW]
    fp = fingerprint(a.text)
    for ts, f2 in ev:
        if f2 == fp:
            ag["events"] = ev
            ag["suppressed"] = ag.get("suppressed", 0) + 1
            save(d)
            print("dedup")
            print("6 小时内同内容已发过，本次丢弃")
            return 0

    short = [e for e in ev if now - e[0] < BURST_SHORT_W]
    mid = [e for e in ev if now - e[0] < BURST_MID_W]
    ev.append([now, fp])
    ag["events"] = ev
    ag["day_count"] = ag.get("day_count", 0) + 1

    mute = None
    if len(short) + 1 >= BURST_SHORT_N:
        mute = "10 分钟内 %d 条" % (len(short) + 1)
    elif len(mid) + 1 >= BURST_MID_N:
        mute = "30 分钟内 %d 条" % (len(mid) + 1)

    # 2026-12-13 修：日配额超额不再算刷屏（不再静音、不再唤醒 main），
    # 只降级为「静默丢弃 + 记录」，alert 级别永远放行。
    if mute is None and ag["day_count"] > DAILY_CAP and a.level != "alert":
        ag["suppressed"] = ag.get("suppressed", 0) + 1
        log_burst({"at": time.strftime("%FT%T"), "agent": a.agent, "reason": "quota",
                   "level": a.level, "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("quota")
        print("当日第 %d 条超过上限 %d，静默丢弃（不静音、不唤醒）" % (ag["day_count"], DAILY_CAP))
        return 0

    if mute and a.level == "alert":
        # 告警永不静音：只记录，照常投递
        log_burst({"at": time.strftime("%FT%T"), "agent": a.agent, "reason": "alert-" + mute,
                   "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("allow")
        print("alert 级不受静音限制，已记录")
        return 0

    if mute:
        ag["muted_until"] = now + MUTE_SECONDS
        log_burst({"at": time.strftime("%FT%T"), "agent": a.agent, "reason": mute,
                   "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("mute")
        print("已静音 %s 60 分钟（%s）；本条放行作为最后一条" % (a.agent, mute))
        print("NOTICE=【静音】%s 触发刷屏阈值（%s），已自动静音 60 分钟，本条是最后一条。果果会去查根因。" % (a.agent, mute))
        return 0

    save(d)
    print("allow")
    return 0

if __name__ == "__main__":
    sys.exit(main())
