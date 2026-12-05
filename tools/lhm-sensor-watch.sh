#!/bin/bash
# lhm-sensor-watch.sh — 第二层看护：计划任务在跑、但 LHM 没吐出传感器数据
# 分工：果果的 oc-lhm-watchdog 管「任务是否在跑」；本脚本管「任务在跑但数据为假」。
# 异常只报果果（agent:main:main），不直发主公。5 分钟粒度由 oc-lhm-sensor-watch.timer 触发。
# 回滚：systemctl --user disable --now oc-lhm-sensor-watch.timer && rm 本脚本与对应 .service/.timer
set -u
export PATH=/usr/local/bin:/usr/bin:/bin
FAST="/mnt/c/Users/J/AppData/Local/Temp/hm-fast.json"
STATE="/home/j/.openclaw/workspace/state/work/lhm-sensor-watch.state"
LOG="/home/j/.openclaw/workspace/state/work/lhm-sensor-watch.log"
MSG="/home/j/.openclaw/workspace/tools/agent-msg.sh"
NOW=$(date +%s)

alert() {  # $1=正文；发送失败落账，不静默
  if ! "$MSG" send main "$1" >>"$LOG" 2>&1; then
    printf '%s ALERT_FAIL %s\n' "$(date -Is)" "$1" >>"$LOG"
  fi
}

RES=$(python3 - "$FAST" "$NOW" <<'PY'
import json,os,sys
p,now=sys.argv[1],int(sys.argv[2])
try:
    st=os.stat(p); age=now-int(st.st_mtime)
except OSError:
    print("ABSENT 0 采集文件不存在"); raise SystemExit
try:
    d=json.load(open(p,encoding="utf-8"))
except Exception as e:
    print("BADJSON %d 解析失败 %s"%(age,type(e).__name__)); raise SystemExit
lhm=d.get("lhm") or {}
if not lhm.get("up"):
    print("TASKDOWN %d 任务未运行（归果果第一层看护）"%age); raise SystemExit
if age>180:
    print("STALE %d 采集停更 %d 秒"%(age,age)); raise SystemExit
cpu=lhm.get("cpuTempC")
fans=[f for f in (lhm.get("fans") or []) if (f or {}).get("rpm")]
disks=[x for x in (lhm.get("disks") or []) if (x or {}).get("tempC")]
if cpu in (None,0) or not fans:
    print("NOFAKE %d 任务在跑但无数据 cpu=%s fans=%d"%(age,cpu,len(fans))); raise SystemExit
print("OK %d cpu=%s fans=%d disks=%d"%(age,cpu,len(fans),len(disks)))
PY
)
KIND=$(printf '%s' "$RES" | awk '{print $1}')
DETAIL=$(printf '%s' "$RES" | cut -d' ' -f3-)
ISBAD=0
case "$KIND" in ABSENT|BADJSON|STALE|NOFAKE) ISBAD=1;; esac
LK=""; LA=0
if [ -f "$STATE" ]; then
  LK=$(awk '{print $1}' "$STATE" 2>/dev/null)
  LA=$(awk '{print $2}' "$STATE" 2>/dev/null)
  [ -z "$LA" ] && LA=0
fi
if [ "$ISBAD" = "1" ]; then
  if [ "$KIND" != "$LK" ] || [ $((NOW-LA)) -ge 3600 ]; then
    alert "[LHM第二层看护] $KIND：$DETAIL（5 分钟粒度；状态变化即报，持续异常每小时一次）"
    LA=$NOW
  fi
else
  if [ -n "$LK" ] && [ "$LK" != "OK" ]; then
    alert "[LHM第二层看护] 恢复：$DETAIL"
    LA=$NOW
  fi
fi
printf '%s %s %s\n' "$KIND" "$LA" "$RES" > "$STATE"
exit 0
