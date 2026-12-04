#!/usr/bin/env bash
# 果果助手外网地址同步（2026-12-04 v2）：按 cloudflared → serveo → localhost.run 顺序挑一个"本地可验证"的隧道 URL
# 写 state/guoguo-tunnel.url 与 state/guoguo-tunnel.url-token（带 ?k=token），变化时通知干活管家
set -u
W=/home/j/.openclaw/workspace
LOG="${1:-$W/state/guoguo-tunnel.log}"
OUT=$W/state/guoguo-tunnel.url
TOKF=$W/state/guoguo-tunnel.url-token
PREV=$(cat "$OUT" 2>/dev/null || true)
TOKEN=$(grep -oE 'k=[0-9a-f]+' "$TOKF" 2>/dev/null | head -1 | cut -d= -f2)
PORT=8899

probe() { # 本地用 Host 头验证隧道域名确实指向本机面板
  local host=$1
  local code
  code=$(curl -s -o /dev/null -m 8 -w '%{http_code}' -H "Host: $host" "http://127.0.0.1:$PORT/" 2>/dev/null)
  [ "$code" = "200" ] || [ "$code" = "401" ]
}

URL=""
PICK=""
# 1) cloudflared quick tunnel（从 journal 取最新域名，必须 active）
if systemctl --user is-active --quiet cloudflared-guoguo 2>/dev/null; then
  C=$(journalctl --user -u cloudflared-guoguo --since '-24h' --no-pager 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1)
  if [ -n "$C" ] && probe "${C#https://}"; then URL=$C; PICK=cloudflared; fi
fi
# 2) serveo
if [ -z "$URL" ]; then
  C=$(grep -aoE 'https://[a-zA-Z0-9.-]+\.serveousercontent\.com' "$W/state/guoguo-tunnel-serveo.log" 2>/dev/null | tail -1)
  if [ -n "$C" ] && probe "${C#https://}"; then URL=$C; PICK=serveo; fi
fi
# 3) localhost.run
if [ -z "$URL" ]; then
  C=$(grep -aoE 'https://[a-zA-Z0-9.-]+\.(app\.lhr\.life)' "$W/state/work/tunnel-lhr.log" 2>/dev/null | tail -1)
  if [ -n "$C" ] && probe "${C#https://}"; then URL=$C; PICK=lhr; fi
fi

if [ -z "$URL" ]; then echo NO_URL; exit 0; fi   # 无 URL 属外部依赖，不判红
if [ "$URL" != "$PREV" ]; then
  printf '%s\n' "$URL" > "$OUT"; chmod 644 "$OUT"
  if [ -n "$TOKEN" ]; then
    printf '%s/?k=%s\n' "$URL" "$TOKEN" > "$TOKF"; chmod 600 "$TOKF"
  fi
  bash $W/tools/agent-msg.sh send work "[果果] 面板外网地址已就绪（$PICK）：$URL 访问时加 ?k=<token>。无 token 401。" >/dev/null 2>&1 || true
  echo "UPDATED[$PICK] $URL"
else
  echo "SAME[$PICK] $URL"
fi
