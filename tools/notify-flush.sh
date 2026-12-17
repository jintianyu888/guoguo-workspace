#!/usr/bin/env bash
# notify-flush.sh — 重放静默窗期间入队的通知（v2 2026-12-17）
# 队列 state/notify-queue/*.json；失败进 dead/ 并 webhook 告警；队列保留 7 天
# v2：普通通知按 (account,target) 合并成 1 条摘要，独立桶 notify-flush（不再沿用原 agent 重复计桶触发静音）；
#     alert 逐条仍走 --alert（webhook 优先）；每组每次最多 30 条，溢出留存下轮不丢。
# 用法: bash tools/notify-flush.sh [--dry-run]
set -u
W=/home/j/.openclaw/workspace
Q="${NOTIFY_QUEUE_DIR:-$W/state/notify-queue}"
LOG="$W/state/work/notify-flush.log"
LOCK="$W/state/work/.notify-flush.lock"
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1
export PATH=/home/j/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
mkdir -p "$Q" "$Q/dead" "$(dirname "$LOG")"
log(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 1048576 ]; then tail -c 512K "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi

exec 9>"$LOCK"
if ! flock -n 9; then log "SKIP 已有 flush 在跑"; exit 0; fi

python3 - "$W" "$Q" "$DRY" "$LOG" <<'PY'
import glob, json, os, subprocess, sys, time

W, Q, DRY, LOG = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
DEAD = os.path.join(Q, "dead")
os.makedirs(DEAD, exist_ok=True)

def log(s):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%F %T"), s))
    except Exception:
        pass

def send(env_extra, args):
    env = dict(os.environ)
    env.update(env_extra)
    env["NOTIFY_NOQUEUE"] = "1"
    env["NOTIFY_NOFLUSH"] = "1"
    try:
        r = subprocess.run(["bash", os.path.join(W, "tools", "notify.sh")] + args,
                           capture_output=True, text=True, timeout=200, env=env)
        return r.returncode == 0
    except Exception:
        return False

sent = fail = merged = left = 0
now = time.time()

# 0) 7 天前旧件进 dead
for f in sorted(glob.glob(os.path.join(Q, "*.json"))):
    try:
        if now - os.path.getmtime(f) > 7 * 86400:
            os.replace(f, os.path.join(DEAD, os.path.basename(f)))
            log("EXPIRE " + os.path.basename(f))
    except Exception:
        pass

# 1) 读队列，坏件进 dead
alerts, normals = [], {}
for f in sorted(glob.glob(os.path.join(Q, "*.json"))):
    try:
        d = json.load(open(f, encoding="utf-8"))
    except Exception:
        os.replace(f, os.path.join(DEAD, os.path.basename(f)))
        fail += 1
        log("BAD %s 无法解析" % os.path.basename(f))
        continue
    msg = str(d.get("message") or "")
    if not msg.strip():
        os.replace(f, os.path.join(DEAD, os.path.basename(f)))
        fail += 1
        log("BAD %s 空消息" % os.path.basename(f))
        continue
    rec = {"f": f, "msg": msg, "agent": d.get("agent") or "unknown",
           "acc": str(d.get("account") or ""), "tgt": str(d.get("target") or ""),
           "ts": str(d.get("ts") or "")}
    if str(d.get("alert", 0)) == "1":
        alerts.append(rec)
    else:
        normals.setdefault((rec["acc"], rec["tgt"]), []).append(rec)

# 2) alert 逐条补发（--alert 走 webhook 优先）
for r in alerts:
    if DRY:
        print("[dry][alert] " + r["msg"])
        sent += 1
        continue
    env = {"NOTIFY_ALERT": "1", "NOTIFY_AGENT": "notify-flush",
           "NOTIFY_ACCOUNT": r["acc"] or "maint"}
    if r["tgt"]:
        env["NOTIFY_TARGET"] = r["tgt"]
    ok = send(env, ["--alert", r["msg"]])
    if ok:
        os.remove(r["f"]); sent += 1; log("SENT-ALERT %s %s" % (os.path.basename(r["f"]), r["msg"][:40]))
    else:
        os.replace(r["f"], os.path.join(DEAD, os.path.basename(r["f"])))
        fail += 1; log("FAIL->dead %s %s" % (os.path.basename(r["f"]), r["msg"][:40]))

# 3) 普通通知按 (account,target) 合并成 1 条摘要；每组最多 30 条，溢出留下轮
MAXN = 30
for (acc, tgt), items in normals.items():
    batch, rest = items[:MAXN], items[MAXN:]
    left += len(rest)
    lines = ["📦 静默窗补发｜%d 条（原文见 state/notify-queue，已发即清）" % len(batch)]
    for r in batch:
        t = " ".join(r["msg"].split())
        if len(t) > 120:
            t = t[:120] + "…"
        ts = r["ts"][5:16].replace("T", " ")
        lines.append("· [%s][%s] %s" % (ts or "?", r["agent"], t))
    if rest:
        lines.append("…另有 %d 条留待下轮补发" % len(rest))
    body = "\n".join(lines)
    if DRY:
        print(body)
        merged += len(batch)
        continue
    env = {"NOTIFY_AGENT": "notify-flush", "NOTIFY_ACCOUNT": acc or "maint"}
    if tgt:
        env["NOTIFY_TARGET"] = tgt
    ok = send(env, [body])
    if ok:
        for r in batch:
            try: os.remove(r["f"])
            except Exception: pass
        sent += 1; merged += len(batch)
        log("SENT-DIGEST n=%d left=%d tgt=%s" % (len(batch), len(rest), tgt[:40]))
    else:
        for r in batch:
            try: os.replace(r["f"], os.path.join(DEAD, os.path.basename(r["f"])))
            except Exception: pass
        fail += 1; log("FAIL->dead digest n=%d tgt=%s" % (len(batch), tgt[:40]))

# 4) dead/ 超过 50 个告警一次（防静默丢件）
try:
    dn = len([x for x in os.listdir(DEAD) if x.endswith(".json")])
except Exception:
    dn = 0
if dn >= 50 and not DRY:
    send({"NOTIFY_ALERT": "1", "NOTIFY_AGENT": "notify-flush"},
         ["--alert", "通知补发积压：dead/%d 条失败件，需人工看 %s" % (dn, LOG)])

print("notify-flush: sent=%d fail=%d dead=%d merged=%d left=%d" % (sent, fail, dn, merged, left))
sys.exit(3 if fail > 0 else 0)
PY
rc=$?
log "DONE rc=$rc"
exit $rc
