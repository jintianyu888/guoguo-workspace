#!/usr/bin/env bash
# vpn-ensure.sh —— 需要外网前调用：确保慢头云已开并记 last-used，空闲 10 分钟后自动关
set -uo pipefail
W=/home/j/.openclaw/workspace
HOST=${PROXY_HOST:-$(ip route | awk '/default/ {print $3; exit}')}
PORT=${PROXY_PORT:-7891}
STATE=$W/state/work
LAST=$STATE/vpn-last-used
LOG=$STATE/vpn-auto.log
IDLE=${VPN_IDLE_SEC:-600}
mkdir -p "$STATE"
probe() { timeout 6 curl -s -o /dev/null -w '%{http_code}' -x "http://$HOST:$PORT" https://www.google.com/generate_204 2>/dev/null; }
ok=0
code=$(probe); case "$code" in 200|204|301|302) ok=1;; esac
if [ "$ok" != 1 ]; then
  bash "$W/tools/vpn-ctl.sh" on >/dev/null 2>&1
  for i in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    code=$(probe); case "$code" in 200|204|301|302) ok=1; break;; esac
  done
fi
if [ "$ok" != 1 ]; then
  echo "$(date '+%F %T') ensure FAIL code=$code" >> "$LOG"
  exit 1
fi
date +%s > "$LAST"
if ! systemctl --user is-active --quiet vpn-idle.timer 2>/dev/null; then
  systemd-run --user --quiet --collect --unit=vpn-idle --on-active=120 --property=Type=oneshot /bin/bash "$W/tools/vpn-idle-check.sh" 2>/dev/null || true
fi
exit 0
