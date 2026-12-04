#!/usr/bin/env bash
# r48-full-health.sh — R48：升级/重启后 2 小时内必须有全面体检报告，且 FAIL=0（零 token）
set -u
W=/home/j/.openclaw/workspace
NOW=$(date +%s)
START=$(systemctl --user show -p ActiveEnterTimestamp --value openclaw-gateway 2>/dev/null)
SE=$(date -d "$START" +%s 2>/dev/null || echo 0)
LATEST=$(ls -t $W/state/reports/full-health-*.json 2>/dev/null | head -1)
if [ -z "$LATEST" ]; then echo "R48 FAIL 从未做过全面体检"; exit 1; fi
MT=$(stat -c %Y "$LATEST")
AGE=$((NOW-MT))
SINCE=$((NOW-SE))
RFAIL=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['fail'])" "$LATEST" 2>/dev/null || echo 99)
if [ "$RFAIL" != "0" ]; then echo "R48 FAIL 最近一次体检不合格（FAIL=$RFAIL，$LATEST）"; exit 1; fi
if [ "$SE" -gt 0 ] && [ "$MT" -lt "$SE" ] && [ "$SINCE" -gt 7200 ]; then
  echo "R48 FAIL 网关 ${SINCE}s 前启动，时隔 >2h 仍无新体检报告（最近 $LATEST）"; exit 1; fi
if [ "$AGE" -gt 93600 ]; then echo "R48 FAIL 最近体检已 $((AGE/3600))h 前（>26h）"; exit 1; fi
echo "R48 PASS 最近体检 $((AGE/60)) 分钟前，FAIL=0"; exit 0
