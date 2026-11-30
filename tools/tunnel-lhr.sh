#!/usr/bin/env bash
# 果果助手外网隧道（localhost.run，零账号 SSH 反代）2026-11-30
# 职责：起 SSH 反代 → 抓公网地址 → 写 state/guoguo-tunnel.url → 地址变了通知干活管家
set -uo pipefail
WS=/home/j/.openclaw/workspace
URLFILE="$WS/state/guoguo-tunnel.url"
TOKFILE="$WS/state/guoguo-tunnel.url-token"   # 带 ?k= 的完整地址，600，不外发
LOG="$WS/state/work/tunnel-lhr.log"
mkdir -p "$WS/state/work"
TOKEN="$(grep -m1 '^INFOWIN_VIEW_TOKEN=' /home/j/.config/guoguo/env | cut -d= -f2-)"
LAST=""
echo "[$(date '+%F %T')] tunnel start" >> "$LOG"
while true; do
  ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
      -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes \
      -T -R 80:localhost:8899 nokey@localhost.run 2>&1 | while IFS= read -r line; do
    printf '%s %s\n' "$(date '+%F %T')" "$line" >> "$LOG"
    url=$(printf '%s' "$line" | grep -oE 'https://[a-z0-9]+\.app\.lhr\.life' | head -1 || true)
    if [ -n "$url" ] && [ "$url" != "$LAST" ]; then
      LAST="$url"
      echo "$url" > "$URLFILE"
      printf '%s/?k=%s\n' "$url" "$TOKEN" > "$TOKFILE"; chmod 600 "$TOKFILE"
      bash "$WS/tools/agent-msg.sh" send work "果果助手外网地址（localhost.run）: $url ｜ 带口令完整地址见 $TOKFILE ｜ 无 token 访问应为 401" >> "$LOG" 2>&1 || true
    fi
  done
  echo "[$(date '+%F %T')] ssh exited, retry in 10s" >> "$LOG"
  sleep 10
done
