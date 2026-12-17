#!/usr/bin/env bash
# vpn-idle-check.sh —— 被 transient timer 调用；空闲>=IDLE 就关 VPN，否则续订检查
set -uo pipefail
W=/home/j/.openclaw/workspace
STATE=$W/state/work
LAST=$STATE/vpn-last-used
LOG=$STATE/vpn-auto.log
IDLE=${VPN_IDLE_SEC:-600}
now=$(date +%s)
last=$(cat "$LAST" 2>/dev/null || echo 0)
st=$(bash "$W/tools/vpn-ctl.sh" status 2>/dev/null | tr -d '\r')
case "$st" in *mode=direct*proxyEnable=0*) exit 0;; esac
if [ $((now - last)) -ge "$IDLE" ]; then
  out=$(bash "$W/tools/vpn-ctl.sh" off 2>&1)
  echo "$(date '+%F %T') idle-off $out" >> "$LOG"
else
  rem=$((last + IDLE - now + 2)); [ "$rem" -lt 5 ] && rem=5
  systemd-run --user --quiet --collect --unit="vpn-idle-$(date +%s)" --on-active="${rem}s" --property=Type=oneshot /bin/bash "$W/tools/vpn-idle-check.sh" 2>/dev/null || true
fi
