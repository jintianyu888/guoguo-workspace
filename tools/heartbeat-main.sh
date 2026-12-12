#!/bin/bash
# heartbeat-main.sh v1.2 (2026-12-12) —— 系统巡检（零 token，非心跳本体）
# 说明：模型心跳仍是 cron agentTurn + skipIfScratchEmpty（有事才叫模型）。
# 本脚本只做系统面巡检，作为可选 L1：正常静默、异常告警去重、恒 exit 0（避免与失败哨兵双告警）。
# 手动跑：bash tools/heartbeat-main.sh [-v]
set -uo pipefail
W=/home/j/.openclaw/workspace
OUT="$W/state/work/heartbeat-last.json"
DEDUP="$W/state/work/heartbeat-last-alert.json"
IGN="$W/state/work/heartbeat-ignore.txt"
PROB=()

# 1) 网关健康
code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:18789/health || echo 000)
[ "$code" = "200" ] || PROB+=("gateway health=$code")

# 2) 失败的用户单元（忽略清单里的一行一个）
failed=$(systemctl --user list-units --state=failed --plain --no-legend --no-pager 2>/dev/null | awk '{print $1}')
if [ -n "${failed:-}" ]; then
  while read -r u; do
    [ -z "$u" ] && continue
    if [ -f "$IGN" ] && grep -qxF "$u" "$IGN"; then continue; fi
    PROB+=("failed unit: $u")
  done <<< "$failed"
fi

# 3) 卡住检测：读 stuck.json（stuck-watch.py 恒 exit 0，不能用退出码判断）
if [ -f "$W/state/work/stuck.json" ]; then
  st=$(python3 - "$W/state/work/stuck.json" <<PYEOF
import json,sys,time,os
p=sys.argv[1]
try:
    d=json.load(open(p))
except Exception:
    print("stuck.json 读不出"); raise SystemExit
age=(time.time()-os.path.getmtime(p))/60
if age>180: print("stuck 数据陈旧 %.0f 分钟" % age)
elif d.get("overdue_mine"): print("我的过期任务 %d 件" % len(d["overdue_mine"]))
PYEOF
)
  [ -n "${st// /}" ] && PROB+=("$st")
else
  PROB+=("stuck.json 缺失")
fi

# 4) 盘位：仅当数据新鲜（2 小时内）才信任，否则报陈旧
if [ -f "$W/state/disk/latest.json" ]; then
  bad=$(python3 - "$W/state/disk/latest.json" <<PYEOF
import json,sys,time,os
p=sys.argv[1]
age=(time.time()-os.path.getmtime(p))/3600
if age>2:
    print("盘位数据陈旧 %.1f 小时" % age); raise SystemExit
try:
    d=json.load(open(p))
except Exception:
    print("盘位数据读不出"); raise SystemExit
for v in (d.get("disks") or []):
    pct=v.get("pct") or 0
    if pct>=90: print(str(v.get("label") or v.get("mount"))+":"+str(pct)+"%",end=" ")
PYEOF
)
  [ -n "${bad// /}" ] && PROB+=("盘位告警: $bad")
else
  PROB+=("盘位数据缺失")
fi

if [ ${#PROB[@]} -eq 0 ]; then
  printf '{"ts":"%s","ok":true,"problems":[]}\n' "$(date '+%F %T')" > "$OUT"
  exit 0
fi

msg="系统巡检异常：$(printf '%s；' "${PROB[@]}")"
printf '{"ts":"%s","ok":false,"msg":"%s"}\n' "$(date '+%F %T')" "$msg" > "$OUT"

# 5) 去重：同一条 6 小时内只发一次
verdict=$(python3 - "$msg" "$DEDUP" <<PYEOF
import json,sys,time,hashlib,os
msg,path=sys.argv[1],sys.argv[2]
h=hashlib.sha256(msg.encode()).hexdigest()[:16]
d={}
if os.path.exists(path):
    try: d=json.load(open(path))
    except Exception: d={}
if d.get("hash")==h and time.time()-float(d.get("ts") or 0) < 6*3600:
    print("SKIP_DUP")
else:
    json.dump({"hash":h,"ts":time.time()}, open(path,"w"))
    print("SEND")
PYEOF
)

if [ "$verdict" = "SEND" ]; then
  bash "$W/tools/notify.sh" --alert "$msg" >/dev/null 2>&1 || true
  echo "$msg"
else
  echo "(重复告警已抑制) $msg"
fi
exit 0