#!/usr/bin/env bash
# 果果助手外网地址同步：localhost.run 隧道 URL 抓到写 state/guoguo-tunnel.url，变化 notify 干活管家
set -u
W=/home/j/.openclaw/workspace
LOG="$1"; if [ -z "$LOG" ]; then LOG=$W/state/guoguo-tunnel.log; fi
OUT=$W/state/guoguo-tunnel.url
PREV=$(cat "$OUT" 2>/dev/null || true)
URL=$(grep -oE 'https://[a-zA-Z0-9.-]+\.(app\.lhr\.life|serveousercontent\.com)' "$LOG" 2>/dev/null | tail -1)
if [ -z "$URL" ]; then echo NO_URL; exit 1; fi
if [ "$URL" != "$PREV" ]; then
  printf '%s\n' "$URL" > "$OUT"
  chmod 644 "$OUT"
  bash $W/tools/agent-msg.sh send work "[果果] 面板外网地址已就绪（ssh 隧道 localhost.run）：$URL 访问时加 ?k=<token>。无 token 401，带 token 200。服务 guoguo-tunnel-lhr.service。" >/dev/null 2>&1 || true
  echo "UPDATED $URL"
else
  echo "SAME $URL"
fi
