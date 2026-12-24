#!/bin/bash
# verify-h-space.sh — 验 H 盘备份自动保留机制（2026-12-24）
set -u
cd /home/j/.openclaw/workspace || exit 2
pct=$(df -P /mnt/h | awk 'NR==2{gsub(/%/,"",$5);print $5}')
[ "${pct:-100}" -lt 85 ] || { echo "FAIL H=${pct}%"; exit 1; }
test -f state/work/backup-policy-allow-delete || { echo "FAIL 自动删除开关缺失"; exit 1; }
python3 tools/backup-policy.py >/dev/null 2>&1 || { echo "FAIL 策略引擎异常"; exit 1; }
echo "H_OK H=${pct}% 开关=on 引擎=ok"
