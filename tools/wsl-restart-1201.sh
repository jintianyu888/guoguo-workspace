#!/bin/bash
# 2026-12-01 21:36 应用 24G 内存配置：45s 后关 WSL，21:37 计划任务自动拉起
LOG=/home/j/.openclaw/workspace/state/work/wsl-restart-1201.log
echo "$(date '+%F %T') 等待 45s 后 wsl --shutdown" >> "$LOG"
sleep 45
echo "$(date '+%F %T') 执行 shutdown" >> "$LOG"
/mnt/c/Windows/System32/wsl.exe --shutdown >> "$LOG" 2>&1
echo "$(date '+%F %T') shutdown 命令返回（若到此说明未立即杀死）" >> "$LOG"

