#!/usr/bin/env bash
# self-rotate.sh — 任意管家自轮换（2026-12-06；参数化支持所有管家）
# 用法:
#   bash tools/self-rotate.sh --agent print            摘要 + 通知 + 60s 后脱离网关重置并唤醒
#   bash tools/self-rotate.sh --agent print --dry      只写摘要并打印目标会话
#   bash tools/self-rotate.sh --agent print --now      立即重置并唤醒（detached 单元调用）
set -uo pipefail
W=/home/j/.openclaw/workspace
CLI=/home/j/.npm-global/bin/openclaw
OWNER=ou_74fec7bc81cc6ec6d2b4de1c0967923b
AGENT=main; MODE=run
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) AGENT="${2:-}"; shift 2;;
    --agent=*) AGENT="${1#*=}"; shift;;
    --dry) MODE=dry; shift;;
    --now) MODE=now; shift;;
    *) echo "未知参数 $1"; exit 2;;
  esac
done
[ -n "$AGENT" ] || { echo "--agent 不能为空"; exit 2; }
LOG="$W/state/work/self-rotate.log"
STAMP="$W/state/work/.self-rotate-$AGENT.running"
PY_KEY='import json,os,sys
a=os.environ["AGENT"]; own=os.environ["OWNER"]
d=json.load(sys.stdin).get("sessions",[])
pref="agent:%s:feishu:direct:%s"%(a,own)
cand=[s for s in d if s.get("key","").startswith("agent:%s:"%a)]
dirs=sorted([s for s in cand if ":feishu:direct:" in s["key"]], key=lambda s: s.get("lastActivity") or s.get("updatedAt") or 0)
maink=[s for s in cand if s["key"]=="agent:%s:main"%a]
print(pref if any(s["key"]==pref for s in cand) else (dirs[-1]["key"] if dirs else (maink[0]["key"] if maink else "")))'
log(){ echo "[$(date '+%F %T')][$AGENT] $*" >> "$LOG"; }
resolve_key(){
  "$CLI" sessions --all-agents --json --limit 400 2>/dev/null | AGENT="$AGENT" OWNER="$OWNER" python3 -c "$PY_KEY" 2>/dev/null
}

if [ "$MODE" = "now" ]; then
  KEY=$(resolve_key)
  if [ -z "$KEY" ]; then log "找不到 $AGENT 的会话，放弃"; exit 1; fi
  log "开始重置 $KEY"
  rm -f "$STAMP"
  "$CLI" gateway call sessions.reset --params "{\"key\":\"$KEY\"}" --json --timeout 20000 >> "$LOG" 2>&1
  sleep 8
  log "唤醒新会话"
  MSG="【自轮换接续】先读 $W/state/rollover/$AGENT-latest.md，然后一句话回执「已接续：…」并列出未完成事项，先不要动手。"
  if [ "$AGENT" = "main" ]; then
    "$CLI" agent --agent main --channel feishu --deliver -m "$MSG" >> "$LOG" 2>&1
  else
    bash "$W/tools/agent-msg.sh" send "$AGENT" "$MSG" >> "$LOG" 2>&1
  fi
  log "完成"
  exit 0
fi

[ -f "$STAMP" ] && { echo "$AGENT 自轮换已在进行（$STAMP）"; exit 0; }

echo "1/3 生成摘要…"
if [ "$AGENT" = "main" ]; then
  python3 "$W/tools/butler-rollover.py" --dry-run --agents __none__ 2>&1 | tail -1
else
  ROLLOVER_BUSY_MIN=0 python3 "$W/tools/butler-rollover.py" --digest-only --agents "$AGENT" 2>&1 | tail -3
fi
if [ -f "$W/state/rollover/$AGENT-latest.md" ]; then ls -l "$W/state/rollover/$AGENT-latest.md"; else echo "警告：摘要未生成"; fi

if [ "$MODE" = "dry" ]; then echo "2/3 [dry] 目标会话 key: $(resolve_key)"; exit 0; fi

touch "$STAMP"
echo "2/3 通知主公…"
if [ "${SELF_ROTATE_QUIET:-0}" != "1" ]; then
  timeout 60 bash "$W/tools/notify.sh" "【自轮换·$AGENT】上下文到阈值，摘要已写，60 秒后自动重置并接续。" >/dev/null 2>&1
fi
echo "3/3 60 秒后脱离网关执行…"
systemd-run --user --collect --on-active=60s --unit="oc-self-rotate-$AGENT-$(date +%H%M%S)" /bin/bash "$W/tools/self-rotate.sh" --agent "$AGENT" --now 2>&1 | tail -2
