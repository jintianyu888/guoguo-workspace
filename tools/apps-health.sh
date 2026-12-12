#!/usr/bin/env bash
# apps-health.sh —— 应用栈自动看护（零 token，2026-12-12 主公令：APP 要能稳定用）
# 检查各应用端口；挂了先 restart 对应 unit，再验一次；状态翻转才播报。
set -u
W=/home/j/.openclaw/workspace
ST=$W/state/work
mkdir -p "$ST"
STATE=$ST/apps-health.json
LOG=$ST/apps-health.log
NOTIFY=$W/tools/notify.sh
log(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

[ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 524288 ] && { tail -c 256K "$LOG" > "$LOG.t"; mv "$LOG.t" "$LOG"; }

check(){
  local unit=$1 port=$2 path=${3:-/}
  local code
  code=$(curl -s -o /dev/null -m 4 -w '%{http_code}' "http://127.0.0.1:$port$path" 2>/dev/null || echo 000)
  if [ "$code" != 000 ] && [ "$code" -lt 500 ]; then echo "ok $code"; return 0; fi
  log "FAIL $unit :$port -> $code, restart"
  systemctl --user reset-failed "$unit" >/dev/null 2>&1
  systemctl --user restart "$unit" >/dev/null 2>&1 || systemctl --user start "$unit" >/dev/null 2>&1
  sleep 4
  code=$(curl -s -o /dev/null -m 6 -w '%{http_code}' "http://127.0.0.1:$port$path" 2>/dev/null || echo 000)
  if [ "$code" != 000 ] && [ "$code" -lt 500 ]; then
    log "RECOVERED $unit :$port -> $code"
    echo "recovered $code"
  else
    log "STILL-BAD $unit :$port -> $code"
    echo "bad $code"
  fi
}

# unit:port:path（端口以当前实跑为准）
MAPS=(
  "guoguo:8899:/"
  "guopan:18888:/"
  "oc-caipu:18893:/api/data"
  "maker-cam-live:8099:/health"
  "oc-jikuang-a:18892:/"
)

RESULT="{"
FIRST=1
ALERT=""
for m in "${MAPS[@]}"; do
  IFS=: read -r unit port path <<< "$m"
  # 顺带自愈：unit 必须 enabled，否则重启后不会自己起来
  if [ "$(systemctl --user is-enabled "$unit" 2>/dev/null)" != enabled ]; then
    log "ENABLE $unit"
    systemctl --user enable "$unit" >/dev/null 2>&1
  fi
  st=$(check "$unit" "$port" "$path")
  [ $FIRST -eq 1 ] || RESULT+=","
  FIRST=0
  RESULT+="\"$unit\":\"${st%% *}\""
  case "$st" in
    bad*) ALERT+="$unit(:$port) 起不来；" ;;
  esac
done
RESULT+="}"

PREV=""
[ -f "$STATE" ] && PREV=$(cat "$STATE")
printf '%s' "$RESULT" > "$STATE"

if [ -n "$ALERT" ]; then
  log "ALERT $ALERT"
  if [ "$PREV" != "$RESULT" ] && [ -x "$NOTIFY" ]; then
    "$NOTIFY" --alert "应用看护：$ALERT 已尝试重启仍不可用，日志 $LOG" >/dev/null 2>&1 || true
  fi
fi
exit 0
