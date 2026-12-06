#!/usr/bin/env bash
# ctx-auto-rotate.sh — 任意/全部管家上下文超阈值自动轮换（2026-12-06）
# 用法:
#   bash tools/ctx-auto-rotate.sh --agent print [--threshold 150000] [--dry-run]
#   bash tools/ctx-auto-rotate.sh --all [--threshold 150000] [--dry-run] [--busy-min 10]
# --all 扫全部管家，超阈值的各写摘要并自轮换，最后给主公发一条汇总；活跃中的跳过。
set -uo pipefail
W=/home/j/.openclaw/workspace
CLI=/home/j/.npm-global/bin/openclaw
AGENT=main; ALL=0; DRY=0; BUSY=10; THRESH="${CTX_THRESHOLD:-150000}"
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) AGENT="${2:-main}"; shift 2;;
    --agent=*) AGENT="${1#*=}"; shift;;
    --all) ALL=1; shift;;
    --dry-run) DRY=1; shift;;
    --busy-min) BUSY="${2:-10}"; shift 2;;
    --busy-min=*) BUSY="${1#*=}"; shift;;
    --threshold) THRESH="${2:-150000}"; shift 2;;
    --threshold=*) THRESH="${1#*=}"; shift;;
    *) shift;;
  esac
done

PY_ONE='import json,os,sys
a=os.environ["AGENT"]
d=json.load(sys.stdin).get("sessions",[])
b=0
for s in d:
    if s.get("key","").startswith("agent:%s:"%a):
        b=max(b,int(s.get("totalTokens") or 0))
print(b)'

PY_ALL='import json,os,sys,time
d=json.load(sys.stdin).get("sessions",[])
th=int(os.environ["TH"]); busy=int(os.environ["BUSY"])*60
now=time.time()*1000
best={}
for s in d:
    k=s.get("key","")
    if not k.startswith("agent:"): continue
    a=k.split(":")[1]
    tok=int(s.get("totalTokens") or 0)
    ts=float(s.get("updatedAt") or 0)
    cur=best.get(a)
    if cur is None or tok>cur[0]: best[a]=(tok,ts)
for a,(tok,ts) in sorted(best.items(), key=lambda x:-x[1][0]):
    if tok<th: continue
    age=int((now-ts)/1000.0) if ts else 999999
    print("%s %d %d %s" % (a, tok, age, "busy" if age<busy else "idle"))'

if [ "$ALL" = "1" ]; then
  OUT=$("$CLI" sessions --all-agents --json --limit 400 2>/dev/null | TH="$THRESH" BUSY="$BUSY" python3 -c "$PY_ALL")
  echo "[$(date '+%F %T')] 全管家扫描 threshold=$THRESH busy=${BUSY}m"
  [ -z "$OUT" ] && { echo '无管家超阈值'; exit 0; }
  echo "$OUT"
  [ "$DRY" = "1" ] && { echo '[dry] 以上会被轮换'; exit 0; }
  LIST=''; SKIP=''
  while read -r a tok age st; do
    [ -z "${a:-}" ] && continue
    k=$(awk -v t="$tok" 'BEGIN{printf "%.0fk",t/1000}')
    if [ "$st" = "busy" ]; then SKIP="$SKIP $a(${age}s前)"; continue; fi
    echo "轮换 $a ($tok tokens)"
    SELF_ROTATE_QUIET=1 bash "$W/tools/self-rotate.sh" --agent "$a" >/dev/null 2>&1
    LIST="$LIST $a($k)"
  done <<< "$OUT"
  WAN=$(awk -v t="$THRESH" 'BEGIN{printf "%.0f万",t/10000}')
  if [ -n "$LIST" ]; then
    MSG="【自动轮换】这些管家上下文超 $WAN，已各写摘要并自轮换：$LIST 。新会话自己接续，你不用管。"
  else
    MSG='【自动轮换】无管家需要轮换。'
  fi
  [ -n "$SKIP" ] && MSG="$MSG 活跃中先跳过：$SKIP（等夜间统一轮换）。"
  echo "$MSG"
  timeout 60 bash "$W/tools/notify.sh" "$MSG" >/dev/null 2>&1 || true
  exit 0
fi

now=$("$CLI" sessions --all-agents --json --limit 400 2>/dev/null | AGENT="$AGENT" python3 -c "$PY_ONE" 2>/dev/null)
now=${now:-0}
echo "[$(date '+%F %T')] $AGENT tokens=$now threshold=$THRESH"
if [ "$now" -ge "$THRESH" ] 2>/dev/null; then
  if [ "$DRY" = "1" ]; then echo "[dry] 会轮换 $AGENT"; exit 0; fi
  echo "触发 $AGENT 自轮换"
  exec bash "$W/tools/self-rotate.sh" --agent "$AGENT"
fi
