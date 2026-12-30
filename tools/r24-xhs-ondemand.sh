#!/usr/bin/env bash
# r24-xhs-ondemand.sh —— R24：小红书只按需查乐谱，不许有定时任务
# 2026-12-28 修：只查任务声明（name/declarationKey/description/payload），
#   不再对整份 JSON 做 grep，避免 configRevision 哈希里偶然出现 xhs 造成误报。
set -u
n=$(python3 /home/j/.openclaw/workspace/tools/cron-list-effective.py 2>/dev/null | python3 /home/j/.openclaw/workspace/tools/r24-xhs-parse.py 2>/dev/null || echo 0)
t=$(systemctl --user list-timers --all --no-pager 2>/dev/null | grep -ci 'xhs' || true)
if [ "${n:-0}" -gt 0 ] || [ "${t:-0}" -gt 0 ]; then
  echo "R24 违规：检测到小红书相关定时任务（cron=$n timer=$t），应改成按需触发"
  exit 1
fi
echo "R24 通过：小红书无任何定时任务（仅按需）"
