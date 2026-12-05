#!/bin/bash
# mirror-fresh-check.sh v1.0 (2026-12-05) —— 镜像新鲜度哨兵
# 背景：workspace .git/index.lock 从 2026-11-01 18:23 残留，加 nas-git-push.sh 把错误重定向到 /dev/null，
#       导致镜像停摆一个月无人发现，v1.1 脚本丢失后取证困难（洞#2 关联）。
# 判据：① 工作区仓库无 stale index.lock ② 代码镜像仓最近提交 <3 小时 ③ 工作区 tools 无长期未提交改动
set -u
W=/home/j/.openclaw/workspace
M=/home/j/openclaw-git/guoguo
RC=0
if [ -e "$W/.git/index.lock" ]; then
  AGE=$(( $(date +%s) - $(stat -c %Y "$W/.git/index.lock") ))
  if [ "$AGE" -gt 600 ]; then echo "❌ stale index.lock（$((AGE/60)) 分钟），git 提交会被静默阻塞：$W/.git/index.lock"; RC=1; fi
fi
if [ -d "$M/.git" ]; then
  LT=$(git -C "$M" log -1 --format=%ct 2>/dev/null || echo 0)
  D=$(( $(date +%s) - LT ))
  if [ "$D" -gt 10800 ]; then echo "❌ 代码镜像已 $((D/3600)) 小时未提交（阈值 3h）：$M"; RC=1; else echo "✅ 镜像 $((D/60)) 分钟前提交"; fi
else
  echo "❌ 镜像仓不存在：$M"; RC=1
fi
DIRTY=$(git -C "$W" status --short tools 2>/dev/null | wc -l)
if [ "$DIRTY" -gt 50 ]; then echo "⚠️ workspace tools 有 $DIRTY 个未提交改动（>50 视为失控）"; fi
[ "$RC" = "0" ] && echo "✅ 镜像新鲜度通过"
exit $RC
