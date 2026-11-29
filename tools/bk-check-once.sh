#!/bin/bash
# 一次性：检查今天是否产出了新全量归档，结果推飞书
W=/home/j/.openclaw/workspace
NEW=$(ls -t /mnt/x/openclaw-backups/*.tar.gz 2>/dev/null | head -1)
SZ=$(stat -c%s "$NEW" 2>/dev/null || echo 0)
D=$(basename "$NEW" 2>/dev/null | cut -c1-10)
TODAY=$(date +%F)
if [ "$D" = "$TODAY" ]; then
  bash "$W/tools/notify.sh" "✅ 备份已产出：$D 归档 $(numfmt --to=iec $SZ)（$NEW）" >/dev/null 2>&1
else
  bash "$W/tools/notify.sh" --alert "⚠️ 备份仍未产出：最新归档停在 $D（$(numfmt --to=iec $SZ)），请查看 state/work/bk-run.log" >/dev/null 2>&1
fi
