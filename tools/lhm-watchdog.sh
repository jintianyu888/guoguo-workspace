#!/bin/bash
# lhm-watchdog.sh v1.1 (2026-12-30) —— LibreHardwareMonitor 计划任务守护（零 token、无需管理员）
# 2026-12-30 修：schtasks.exe 静默返回 255/空输出（04:23 后开始），改走 PowerShell Get-ScheduledTask/Start-ScheduledTask。
set -u
LOG=/home/j/.openclaw/workspace/state/work/lhm-watchdog.log
ST=/home/j/.openclaw/workspace/state/work/lhm-watchdog.state
TASK=LibreHardwareMonitor-Admin
PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
say(){ echo "$(date '+%F %T') $*" >>"$LOG"; }
q(){ timeout 25 "$PS" -NoProfile -Command "(Get-ScheduledTask -TaskName '$TASK').State" 2>/dev/null | tr -d '\r' | tail -1; }
run(){ timeout 25 "$PS" -NoProfile -Command "Start-ScheduledTask -TaskName '$TASK'" >/dev/null 2>&1; }
st=$(q)
case "$st" in
  *Running*|*正在运行*|*執行中*|*执行中*) echo 0 >"$ST"; exit 0 ;;
esac
say "任务非运行状态（state=${st:-空}），尝试重启"
if run; then
  sleep 2
  st2=$(q)
  case "$st2" in
    *Running*|*正在运行*|*執行中*|*执行中*) say "已重启 $TASK"; echo 0 >"$ST"; exit 0 ;;
  esac
fi
sleep 8
st2=$(q)
case "$st2" in
  *Running*|*正在运行*|*執行中*|*执行中*) say "复查已在运行，无需重试"; echo 0 >"$ST"; exit 0 ;;
esac
if run; then
  sleep 2; st3=$(q)
  case "$st3" in
    *Running*|*正在运行*|*執行中*|*执行中*) say "重试重启成功 $TASK"; echo 0 >"$ST"; exit 0 ;;
  esac
fi
n=$(cat "$ST" 2>/dev/null || echo 0); n=$((n+1)); echo "$n" >"$ST"
say "重启失败（连续 $n 次，state=${st2:-空}）"
if [ "$n" -ge 3 ]; then
  bash /home/j/.openclaw/workspace/tools/notify.sh "LHM 温度监控连续 $n 次重启失败，需人工处理" >/dev/null 2>&1 || true
fi
exit 1
