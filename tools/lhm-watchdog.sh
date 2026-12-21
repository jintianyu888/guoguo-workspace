#!/bin/bash
# lhm-watchdog.sh v1.0 (2026-12-05) —— LibreHardwareMonitor 计划任务守护（零 token、无需管理员）
# 背景：任务 XML 无 ExecutionTimeLimit，Task Scheduler 默认 PT72H，到点被杀后温度数据消失。
# 本脚本每 10 分钟检查，非 Running 就 schtasks /Run（实测普通权限可用）。
set -u
LOG=/home/j/.openclaw/workspace/state/work/lhm-watchdog.log
ST=/home/j/.openclaw/workspace/state/work/lhm-watchdog.state
TASK=LibreHardwareMonitor-Admin
STX=/mnt/c/Windows/System32/schtasks.exe
say(){ echo "$(date '+%F %T') $*" >>"$LOG"; }
st=$("$STX" /Query /FO CSV /TN "$TASK" 2>/dev/null | iconv -f GBK -t UTF-8 2>/dev/null | tail -1)
case "$st" in
  *Running*|*正在运行*|*執行中*|*执行中*) echo 0 >"$ST"; exit 0 ;;
esac
say "任务非运行状态，尝试重启：$st"
if "$STX" /Run /TN "$TASK" >/dev/null 2>&1; then
  say "已重启 $TASK"
  echo 0 >"$ST"
  exit 0
fi
# 2026-12-21 修：瞬时 /Run 失败（任务退出清理中/状态切换）→ 等 8s 复查并重试一次，降假失败
sleep 8
st2=$("$STX" /Query /FO CSV /TN "$TASK" 2>/dev/null | iconv -f GBK -t UTF-8 2>/dev/null | tail -1)
case "$st2" in
  *Running*|*正在运行*|*執行中*|*执行中*) say "复查已在运行，无需重试"; echo 0 >"$ST"; exit 0 ;;
esac
if "$STX" /Run /TN "$TASK" >/dev/null 2>&1; then
  say "重试重启成功 $TASK"
  echo 0 >"$ST"
  exit 0
fi
n=$(cat "$ST" 2>/dev/null || echo 0); n=$((n+1)); echo "$n" >"$ST"
say "重启失败（连续 $n 次）"
if [ "$n" -ge 3 ]; then
  bash /home/j/.openclaw/workspace/tools/notify.sh "LHM 温度监控连续 $n 次重启失败，需人工处理" >/dev/null 2>&1 || true
fi
exit 1
