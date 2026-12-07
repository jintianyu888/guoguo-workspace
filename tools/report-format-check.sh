#!/bin/bash
# report-format-check.sh — 给主公的报告禁止宽表格（R62）
set -u
cd /home/j/.openclaw/workspace || exit 2
LATEST=$(ls -t state/reports/upgrade-report-*.md 2>/dev/null | head -1)
BAD=0
for f in "$LATEST" docs/系统升级总报告-20260920-20261207.md docs/系统升级总账.md; do
  [ -f "$f" ] || continue
  if grep -qE '^\|' "$f"; then
    echo "红：$f 含宽表格，手机打开会裁切"
    BAD=1
  fi
done
if [ "$BAD" = "0" ]; then echo "绿：报告均为纵向列表，无宽表格"; fi
exit "$BAD"
