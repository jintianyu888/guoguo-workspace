#!/usr/bin/env bash
# self-rotate.sh — 果果自轮换（2026-12-06 主公令）
# 用法: bash tools/self-rotate.sh [--dry]      写摘要 + 通知 + 60 秒后脱离网关执行重置与唤醒
#       bash tools/self-rotate.sh --now        立即重置 main 并唤醒（由 detached 单元调用）
set -uo pipefail
W=/home/j/.openclaw/workspace
CLI=/home/j/.npm-global/bin/openclaw
KEY="agent:main:feishu:direct:ou_74fec7bc81cc6ec6d2b4de1c0967923b"
LOG="$W/state/work/self-rotate.log"
STAMP="$W/state/work/.self-rotate-running"
log(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

if [ "${1:-}" = "--now" ]; then
  log "开始重置 main"
  rm -f "$STAMP"
  "$CLI" gateway call sessions.reset --params "{\"key\":\"$KEY\"}" --json --timeout 20000 >> "$LOG" 2>&1
  sleep 8
  log "唤醒新会话"
  "$CLI" agent --agent main --channel feishu --deliver -m "【自轮换接续】先读 state/rollover/main-latest.md，然后一句话回执「已接续：…」并列出当前未完成事项，先不要动手。" >> "$LOG" 2>&1
  log "完成"
  exit 0
fi

if [ -f "$STAMP" ]; then echo "已有自轮换在进行（$STAMP）"; exit 0; fi

echo "1/3 生成摘要…"
python3 "$W/tools/butler-rollover.py" --dry-run --agents __none__ 2>&1 | tail -2
ls -l "$W/state/rollover/main-latest.md"

if [ "${1:-}" = "--dry" ]; then
  echo "2/3 [dry] 跳过通知与重置；将要重置的 key: $KEY"
  exit 0
fi

touch "$STAMP"
echo "2/3 通知主公…"
timeout 60 bash "$W/tools/notify.sh" "【自轮换】会话上下文已到阈值，摘要已写，60 秒后自动重置并接续。约 1 分钟后我会在新会话回报「已接续」。" >/dev/null 2>&1
echo "3/3 60 秒后脱离网关执行…"
systemd-run --user --collect --on-active=60s --unit="oc-self-rotate-$(date +%H%M%S)" /bin/bash "$W/tools/self-rotate.sh" --now 2>&1 | tail -2
