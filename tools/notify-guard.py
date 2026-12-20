#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notify-guard.py — 通知去抖/限流闸门 v2（2026-12-11 立；2026-12-16 优化）

用法（由 notify.sh 内部调用，不给人直接用）：
  python3 tools/notify-guard.py --agent <id> --script <名> --text "<正文>" [--level alert|important|normal] [--target <t>]
  python3 tools/notify-guard.py --flush-due [--limit 3]

判定（首行 ACTION）：
  allow   放行
  dedup   同桶同指纹 6 小时内重复 → 丢弃（内容已发过）
  mute    同桶 10 分钟内 ≥3 条，或 30 分钟内 ≥6 条 → 静音该桶 60 分钟，只回一条通告
  quota   同桶当日 >20 条（或全部 sys: 桶合计每小时 >60 条）→ 静默丢弃

分档（2026-12-16 主公令：别让静音把有用信息吞了）：
  alert     永不静音/不占日配额（原有）
  important 显式 NOTIFY_IMPORTANT=1 才进入；不受 mute/quota 限制，6h 去重指纹保留数字（内容变了能过）；
            但 10 分钟内 important >6 条仍按刷屏处理（防滥用）
  normal    受 mute/quota 约束

桶（bucket）：
  - 管家（main/maint/backup/model/work/calendar…）：按 agent 分桶
  - 系统脚本（agent 为空或 unknown）：按 sys:<调用脚本名> 分桶，绝不跨脚本互杀

不丢：被 mute/quota 吞掉的全文追加到 state/notify/deferred.jsonl；
     放行时由 notify.sh 调 --flush-due 顺带补发（只读游标 deferred.offset，不删原文）。
"""
import argparse, fcntl, hashlib, json, os, re, sys, time

BASE = os.environ.get("NOTIFY_GUARD_DIR") or os.path.expanduser("~/.openclaw/workspace/state/notify")
STATE = os.path.join(BASE, "guard.json")
BURSTS = os.path.join(BASE, "bursts.jsonl")
DEFERRED = os.path.join(BASE, "deferred.jsonl")
OFFSET = os.path.join(BASE, "deferred.offset")
LOCKF = os.path.join(BASE, "guard.lock")

DEDUP_WINDOW = 6 * 3600          # 同指纹 6 小时
BURST_SHORT_N, BURST_SHORT_W = 3, 600    # 10 分钟 3 条
BURST_MID_N, BURST_MID_W = 6, 1800       # 30 分钟 6 条
MUTE_SECONDS = 3600
DAILY_CAP = 40
IMPORTANT_BURST_N = 6            # important 10 分钟 >6 条只记日志（2026-12-17：不再因多条日程提醒就静音）
IMPORTANT_HARD_N = 20            # important 10 分钟 >20 条才算滥用，硬熔断
GLOBAL_SYS_HOURLY_CAP = 60       # 全部 sys: 桶合计每小时上限
FLUSH_MIN_AGE = 600              # 积压满 10 分钟才补发
FLUSH_MAX_ITEMS = 5
FLUSH_MAX_CHARS = 260
DEFER_MAX_TEXT = 4000
COMPACT_AT = 1_000_000
CAPS = os.path.join(BASE, "caps.json")

def daily_cap(bucket):
    """按桶日配额（state/notify/caps.json，缺省 DAILY_CAP）；非法值一律回退默认。"""
    try:
        v = json.load(open(CAPS, encoding="utf-8")).get(bucket)
        if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 200:
            return DAILY_CAP
        return v
    except Exception:
        return DAILY_CAP

def _lock():
    os.makedirs(BASE, exist_ok=True)
    f = open(LOCKF, "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f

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

def fingerprint(text, strict=False):
    t = text
    if not strict:
        t = re.sub(r"\d+", "#", t)
        t = re.sub(r"[0-9a-f]{8,}", "#", t)
    t = re.sub(r"\s+", "", t)
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:16]

def log_burst(rec):
    os.makedirs(BASE, exist_ok=True)
    try:
        with open(BURSTS, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass

def defer(bucket, level, reason, text):
    """被吞消息全文落盘（不丢）：append-only，flush 用 offset 读，不动原文。"""
    os.makedirs(BASE, exist_ok=True)
    rec = {"at": time.time(), "ts": time.strftime("%F %T"), "bucket": bucket,
           "level": level, "reason": reason, "text": (text or "")[:DEFER_MAX_TEXT]}
    lk = _lock()
    try:
        with open(DEFERRED, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    finally:
        try: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
        except Exception: pass

def _bucket_key(bucket):
    nm = re.sub(r"[^A-Za-z0-9_.-]", "_", bucket or "unknown")[:24]
    return nm + "-" + hashlib.sha1((bucket or "unknown").encode("utf-8")).hexdigest()[:8]


def _rid(r):
    raw = "%s|%s|%s" % (r.get("at", 0), r.get("bucket", ""), r.get("text", ""))
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:20]


def _consumed_path(bucket):
    return os.path.join(BASE, "deferred.consumed." + _bucket_key(bucket) + ".json")


def _save_json_atomic(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)


def _format_flush(bucket, picked):
    if bucket is None:
        head = "📦 积压补发｜静音/限额期间有 %d 条未即时送达（原文见 state/notify/deferred.jsonl）" % len(picked)
    else:
        head = "📦 积压补发｜[%s] 静音/限额期间有 %d 条未即时送达（原文见 state/notify/deferred.jsonl）" % (bucket, len(picked))
    out = [head]
    for r in picked:
        t = " ".join(str(r.get("text") or "").split())
        cap = 300 if r.get("level") == "important" else FLUSH_MAX_CHARS
        if len(t) > cap:
            t = t[:cap] + "…"
        ts = str(r.get("ts") or "")[5:16]
        out.append("· [%s][%s] %s" % (ts or "?", r.get("bucket") or "?", t))
    return "\n".join(out)


def flush_due(limit=FLUSH_MAX_ITEMS, bucket=None):
    """取 >=FLUSH_MIN_AGE 的积压拼摘要。
    bucket=None  → 旧全局游标行为（兼容旧调用）；
    bucket 给定 → 只取同桶，按行指纹「已消费集合」防重（不靠行号，压紧/并发不漂移）。"""
    if not os.path.exists(DEFERRED):
        return ""
    lk = _lock()
    try:
        with open(DEFERRED, "rb") as f:
            data = f.read()
        now = time.time()
        rows = []
        for raw in data.split(b"\n"):
            if not raw.strip():
                continue
            try:
                rows.append(json.loads(raw.decode("utf-8", "replace")))
            except Exception:
                continue
        if bucket is not None:
            if not bucket:
                return ""   # 显式传了空桶：绝不回退全局补发（防跨桶复现）
            cp = _consumed_path(bucket)
            present = set(_rid(r) for r in rows)
            try:
                consumed = set(json.load(open(cp, encoding="utf-8")))
            except FileNotFoundError:
                # 新桶首次：把当前已有行全记为已消费，不倾泻历史积压
                _save_json_atomic(cp, sorted(present))
                return ""
            except Exception:
                consumed = set()
            cset = consumed & present
            picked = []
            for r in rows:
                if (r.get("bucket") or "") != bucket:
                    continue
                rid = _rid(r)
                if rid in cset:
                    continue
                if now - float(r.get("at", 0)) < FLUSH_MIN_AGE:
                    break
                picked.append((rid, r))
                if len(picked) >= max(1, limit):
                    break
            if not picked:
                return ""
            cset |= set(rid for rid, _ in picked)
            if len(cset) > 20000:
                cset = set(sorted(cset)[-20000:])
            _save_json_atomic(cp, sorted(cset))
            return _format_flush(bucket, [r for _, r in picked])

        # ---- legacy：全局游标（仅无 --bucket 的旧调用走这里）----
        try:
            off = int(open(OFFSET).read().strip() or "0")
        except Exception:
            off = 0
        if off > len(data):
            off = 0
        pos = off
        picked = []
        while pos < len(data) and len(picked) < max(1, limit):
            nl = data.find(b"\n", pos)
            if nl == -1:
                break
            raw = data[pos:nl]
            try:
                r = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                pos = nl + 1
                continue
            if now - float(r.get("at", 0)) < FLUSH_MIN_AGE:
                break
            picked.append(r)
            pos = nl + 1
        if not picked:
            return ""
        if pos > COMPACT_AT:
            rest = data[pos:]
            tmp = DEFERRED + ".tmp"
            with open(tmp, "wb") as f:
                f.write(rest)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp, DEFERRED)
            pos = 0
        tmp = OFFSET + ".tmp"
        with open(tmp, "w") as f:
            f.write(str(pos))
            f.flush()
        os.replace(tmp, OFFSET)
        return _format_flush(None, picked)
    finally:
        try: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
        except Exception: pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", default=os.environ.get("OPENCLAW_AGENT_ID") or os.environ.get("OC_AGENT") or "unknown")
    ap.add_argument("--script", default="")
    ap.add_argument("--text", default="")
    ap.add_argument("--level", default="normal")
    ap.add_argument("--target", default="")
    ap.add_argument("--flush-due", action="store_true")
    ap.add_argument("--bucket", default=None)
    ap.add_argument("--limit", type=int, default=FLUSH_MAX_ITEMS)
    a = ap.parse_args()

    if a.flush_due:
        txt = flush_due(a.limit, a.bucket)
        if txt:
            print(txt)
        return 0

    base = (a.agent or "").strip() or "unknown"
    script = (a.script or "").strip()
    level = (a.level or "normal").strip()
    # 2026-12-16：系统脚本按脚本名分桶，不再全部挤在 unknown 里互相触发静音
    if base in ("unknown", ""):
        bucket = "sys:" + (script or "other")
    else:
        bucket = base

    # 2026-12-17：只按「结构化来源」分级（不做文本猜测）——日程管家的提醒一律 important
    if level == "normal" and (bucket == "calendar" or bucket.startswith("calendar:")
                              or script in ("calendar-remind.py", "calendar-conflict.py")):
        level = "important"
        log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "auto-important",
                   "by": "source", "script": script, "sample": (a.text or "")[:120]})

    if not a.text:
        print("allow"); print("BUCKET=" + bucket); return 0

    now = time.time()
    d = load()
    ag = d["agents"].setdefault(bucket, {"events": [], "muted_until": 0, "day": "",
                                         "day_count": 0, "suppressed": 0})

    today = time.strftime("%Y-%m-%d")
    if ag.get("day") != today:
        ag["day"] = today
        ag["day_count"] = 0

    if ag.get("muted_until", 0) > now and level not in ("alert", "important", "digest"):
        ag["suppressed"] = ag.get("suppressed", 0) + 1
        defer(bucket, level, "mute", a.text)
        save(d)
        print("mute")
        print("BUCKET=" + bucket)
        print("静音中，剩余 %d 分钟" % int((ag["muted_until"] - now) / 60))
        return 0

    ev = [e for e in ag["events"] if now - e[0] < DEDUP_WINDOW]
    fp = fingerprint(a.text, strict=(level == "important"))

    # 2026-12-20 fix: digest 级只入汇总队列、不即时推送：保留 6h 去重（只与 digest 去重，键加 D: 隔离），
    # 不计刷屏/日配额、静音中也放行——修 08:00 节点离线 digest 把重启回执 normal 静音的根因。
    if level == "digest":
        dfp = "D:" + fp
        if any(e[1] == dfp for e in ev if len(e) > 2 and e[2] == "digest"):
            ag["events"] = ev
            ag["suppressed"] = ag.get("suppressed", 0) + 1
            save(d)
            print("dedup")
            print("BUCKET=" + bucket)
            print("6 小时内同内容 digest 已入队，本次丢弃")
            return 0
        ev.append([now, dfp, "digest"])
        ag["events"] = ev
        save(d)
        print("allow")
        print("BUCKET=" + bucket)
        print("digest 入汇总队列，不占即时通知额度")
        return 0

    for e in ev:
        if e[1] == fp and not (len(e) > 2 and e[2] == "digest"):
            ag["events"] = ev
            ag["suppressed"] = ag.get("suppressed", 0) + 1
            save(d)
            print("dedup")
            print("BUCKET=" + bucket)
            print("6 小时内同内容已发过，本次丢弃")
            return 0

    # 全局 sys: 兜底（防海量小桶绕过）
    if level == "normal":
        hourly = 0
        for k, v in d["agents"].items():
            if k.startswith("sys:"):
                hourly += sum(1 for e in v.get("events", []) if now - e[0] < 3600 and not (len(e) > 2 and e[2] == "digest"))
        if hourly >= GLOBAL_SYS_HOURLY_CAP:
            ag["suppressed"] = ag.get("suppressed", 0) + 1
            defer(bucket, level, "global-sys-cap", a.text)
            log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "global-sys-cap",
                       "hourly": hourly, "sample": a.text[:200]})
            save(d)
            print("quota")
            print("BUCKET=" + bucket)
            print("系统脚本通知合计每小时已超 %d 条，本条进积压" % GLOBAL_SYS_HOURLY_CAP)
            return 0

    ev.append([now, fp, level])
    ag["events"] = ev
    ag["day_count"] = ag.get("day_count", 0) + 1

    short = [e for e in ev if now - e[0] < BURST_SHORT_W and (len(e) < 3 or e[2] == "normal")]
    mid = [e for e in ev if now - e[0] < BURST_MID_W and (len(e) < 3 or e[2] == "normal")]

    mute = None
    if len(short) >= BURST_SHORT_N:
        mute = "10 分钟内 %d 条" % len(short)
    elif len(mid) >= BURST_MID_N:
        mute = "30 分钟内 %d 条" % len(mid)

    if level == "alert":
        if mute:
            log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "alert-" + mute,
                       "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("allow")
        print("BUCKET=" + bucket)
        print("alert 级不受静音限制，已记录")
        return 0

    if level == "important":
        imp_short = [e for e in ev if now - e[0] < BURST_SHORT_W and len(e) > 2 and e[2] == "important"]
        if len(imp_short) > IMPORTANT_HARD_N:
            # 10 分钟 >20 条 important：只当滥用处理（硬熔断），多条日程提醒不再被静音
            ag["muted_until"] = now + MUTE_SECONDS
            ag["suppressed"] = ag.get("suppressed", 0) + 1
            defer(bucket, level, "important-hard-cap", a.text)
            log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "important-hard-cap",
                       "count": len(imp_short), "sample": a.text[:200]})
            save(d)
            print("mute")
            print("BUCKET=" + bucket)
            print("important 10 分钟内超过 %d 条，按滥用硬熔断 %d 分钟" % (IMPORTANT_HARD_N, MUTE_SECONDS // 60))
            return 0
        if len(imp_short) > IMPORTANT_BURST_N:
            log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "important-burst",
                       "count": len(imp_short), "sample": a.text[:200]})
        save(d)
        print("allow")
        print("BUCKET=" + bucket)
        print("important 级放行（不静音、不占日配额）")
        return 0

    cap = daily_cap(bucket)
    if mute is None and ag["day_count"] > cap and level not in ("alert", "important", "digest"):
        ag["suppressed"] = ag.get("suppressed", 0) + 1
        defer(bucket, level, "quota", a.text)
        log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": "quota",
                   "level": level, "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("quota")
        print("BUCKET=" + bucket)
        print("当日第 %d 条超过上限 %d，静默丢弃（不静音、不唤醒）" % (ag["day_count"], cap))
        return 0

    if mute:
        ag["muted_until"] = now + MUTE_SECONDS
        ag["suppressed"] = ag.get("suppressed", 0) + 1
        defer(bucket, level, "mute-trigger", a.text)
        log_burst({"at": time.strftime("%FT%T"), "agent": bucket, "reason": mute,
                   "day_count": ag["day_count"], "sample": a.text[:200]})
        save(d)
        print("mute")
        print("BUCKET=" + bucket)
        print("已静音 %s %d 分钟（%s）" % (bucket, MUTE_SECONDS // 60, mute))
        print("NOTICE=【静音】%s 触发刷屏阈值（%s），已静音 %d 分钟；期间普通通知进积压稍后补发，重要通知照常放行。果果会去查根因。" % (bucket, mute, MUTE_SECONDS // 60))
        return 0

    save(d)
    print("allow")
    print("BUCKET=" + bucket)
    return 0

if __name__ == "__main__":
    sys.exit(main())
