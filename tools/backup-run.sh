#!/bin/bash
# backup-run.sh v1.1 —— 备份唯一入口（记账 + 预检 + 跑原链路 + 记录结果）
# v1.1 2026-12-12：开工前先验 update-capture 隐私标记（12-12 01:00 全量备份因标记不可读，
#                  跑了 4 小时才在归档写出阶段整批失败）。标记坏了就地原子重修；修不了直接快退，
#                  不浪费 4 小时。
set -u
export PATH=/home/j/.npm-global/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
LED="python3 $W/tools/backup-ledger.py"
LOG="$W/state/work/bk-run.log"

echo "=== $(date "+%F %T") backup-run 开始（v1.1）" >> "$LOG"

# —— 预检 1：update-capture 隐私标记 ——
python3 "$W/tools/bk-marker-precheck.py" --fix >> "$LOG" 2>&1
mkrc=$?
if [ "$mkrc" -eq 2 ]; then
  echo "=== $(date "+%F %T") backup-run 预检失败：update-capture 标记路径不可读 rc=2，未开始即退出" >> "$LOG"
  $LED run-start nightly >/dev/null 2>&1 || true
  exit 9
fi
if [ "$mkrc" -ne 0 ]; then
  echo "=== $(date "+%F %T") backup-run 预检异常 rc=$mkrc，继续但记录在案" >> "$LOG"
fi

before=$($LED count 2>/dev/null || echo 0)
$LED scan >/dev/null 2>&1 || true
RID=$($LED run-start nightly 2>/dev/null || echo "")
echo "=== $(date "+%F %T") backup-run 开始 run=${RID:-none}" >> "$LOG"
bash "$W/tools/backup-with-quiet.sh" bash "$W/tools/nas-push-archive.sh" create
rc=$?
$LED scan >/dev/null 2>&1 || true
after=$($LED count 2>/dev/null || echo 0)
produced=$(( after - before ))
res=ok; [ "$rc" -eq 0 ] || res=fail
[ -n "$RID" ] && $LED run-end "$RID" "$res" "$produced" --note "rc=$rc" >/dev/null 2>&1 || true
echo "=== $(date "+%F %T") backup-run 结束 rc=$rc 新增归档=$produced" >> "$LOG"
exit $rc
