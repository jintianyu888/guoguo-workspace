#!/bin/bash
# cred-migrate-gate.sh —— 由 openclaw-gateway.service 的 ExecStartPre 调用（此刻网关必然未启动）
# 只在 state/work/.cred-migrate-pending 存在时执行一次迁移，然后清标记，避免每次启动都跑。
set -uo pipefail
W=/home/j/.openclaw/workspace
FLAG=$W/state/work/.cred-migrate-pending
[ -f "$FLAG" ] || exit 0
echo "$(date '+%F %T') gate: start" >> "$W/state/work/cred-migrate.log"
bash "$W/tools/cred-migrate-offline.sh" >> "$W/state/work/cred-migrate.log" 2>&1
rc=$?
if [ "$rc" = "0" ]; then
  rm -f "$FLAG"
  echo "$(date '+%F %T') gate: done rc=0, flag cleared" >> "$W/state/work/cred-migrate.log"
else
  echo "$(date '+%F %T') gate: FAILED rc=$rc, flag kept for manual retry" >> "$W/state/work/cred-migrate.log"
fi
exit 0
