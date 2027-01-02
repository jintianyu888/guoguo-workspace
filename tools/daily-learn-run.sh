#!/bin/bash
# daily-learn-run.sh — 每日学新随机定时触发器（systemd timer → 手动运行 disabled automation）
# 2027-01-02 主公令：每天学 1 次，05:00-16:00 随机，结果并入日审B。
set -u
W=/home/j/.openclaw/workspace
JOB=09737db8-a612-4b04-89b6-09f4043acd69
OC=/home/j/.npm-global/bin/openclaw
LOG="$W/state/work/daily-learn-run.log"
LOCK="$W/state/work/.daily-learn-run.lock"
STAMP=$(date +%F)
MARK="$W/state/work/learn/.ran-$STAMP"
mkdir -p "$W/state/work/learn"
[ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 1048576 ] && { tail -c 524288 "$LOG" > "$LOG.t"; mv "$LOG.t" "$LOG"; }
exec 9>"$LOCK"
flock -n 9 || { echo "[$(date '+%F %T')] lock busy, skip" >> "$LOG"; exit 0; }
if [ -f "$MARK" ]; then
  echo "[$(date '+%F %T')] already learned today ($MARK), skip" >> "$LOG"
  exit 0
fi
for attempt in 1 2; do
  echo "[$(date '+%F %T')] start attempt $attempt job=$JOB" >> "$LOG"
  timeout 1000 "$OC" automations run "$JOB" --wait --wait-timeout 15m >> "$LOG" 2>&1
  rc=$?
  echo "[$(date '+%F %T')] attempt $attempt rc=$rc" >> "$LOG"
  if [ "$rc" -eq 0 ]; then
    : > "$MARK"
    echo "[$(date '+%F %T')] success; mark=$MARK" >> "$LOG"
    exit 0
  fi
  [ "$attempt" -eq 1 ] && sleep 30
done
echo "[$(date '+%F %T')] FAILED after 2 attempts; no mark, 日审B 将报告缺交" >> "$LOG"
exit 0
