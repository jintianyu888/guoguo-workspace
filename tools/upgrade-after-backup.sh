#!/bin/bash
# upgrade-after-backup.sh v1 (2026-11-29) — 等备份出归档后自动升级
set -uo pipefail
WS=/home/j/.openclaw/workspace
LOG=$WS/state/work/upgrade-after-backup.log
TGT="$1"
say(){ echo "[$(date "+%F %T")] $*" >> "$LOG"; }
nt(){ timeout 60 bash "$WS/tools/notify.sh" "$1" >/dev/null 2>&1 || true; }
if [ -z "$TGT" ]; then echo "need version"; exit 2; fi
say "===== 等待备份结束，随后升级到 $TGT ====="
n=0
while pgrep -f "openclaw backup create" >/dev/null 2>&1; do
  sleep 60; n=$((n+1))
  if [ $n -ge 360 ]; then say "✗ 等待备份超 6 小时，放弃升级"; nt "⚠️ 升级取消：备份仍未结束"; exit 1; fi
done
for i in $(seq 1 30); do
  last=$(grep "backup-run 结束" "$WS/state/work/bk-run.log" | tail -1)
  case "$last" in *"$(date +%F)"*) break;; esac
  sleep 60
done
say "备份收尾：$last"
RC=$(echo "$last" | grep -oE "rc=[0-9]+" | cut -d= -f2); if [ -z "$RC" ]; then RC=1; fi
NEWA=$(echo "$last" | grep -oE "新增归档=[0-9]+" | cut -d= -f2); if [ -z "$NEWA" ]; then NEWA=0; fi
if [ "$RC" != "0" ]; then
  say "✗ 备份 rc=$RC，按规则取消升级"; nt "⚠️ 升级取消：备份 rc=$RC（新增归档=$NEWA）"; exit 1
fi
if [ "$NEWA" -lt 1 ]; then
  say "✗ 备份 rc=0 但新增归档=0，取消升级"; nt "⚠️ 升级取消：备份未产出归档"; exit 1
fi
sleep 60
say "备份已产出 $NEWA 个归档，开始升级到 $TGT"
bash "$WS/tools/upgrade-panel.sh" --target "$TGT" >> "$LOG" 2>&1
urc=$?
say "升级脚本退出 rc=$urc"
exit $urc
