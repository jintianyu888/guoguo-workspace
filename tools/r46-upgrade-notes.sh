#!/bin/bash
# R46 检查：当前版本必须有「升级变更与影响」简报（主公 2026-12-04 13:31 令）
V=$(openclaw --version 2>/dev/null | grep -oE '[0-9]{4}\.[0-9]+\.[0-9]+' | head -1)
[ -z "$V" ] && { echo "R46 未判定：取不到版本"; exit 2; }
F=/home/j/.openclaw/workspace/state/reports/upgrade-notes-$V.md
if [ ! -f "$F" ]; then
  echo "R46 红：当前版本 $V 无变更简报 → python3 tools/upgrade-changelog.py"
  exit 1
fi
AGE=$(( ( $(date +%s) - $(stat -c %Y "$F") ) / 86400 ))
if [ "$AGE" -gt 14 ]; then
  echo "R46 红：$F 已 $AGE 天未更新"
  exit 1
fi
echo "R46 绿：$V 变更简报在（$AGE 天前）"
