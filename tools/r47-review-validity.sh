#!/bin/bash
# R47：互审稿必须过证据闸；今日有评审但无效占比>30% 判红（忽略 /tmp 自测样本）
set -uo pipefail
L=/home/j/.openclaw/workspace/state/work/review-gate.jsonl
D=$(date +%F)
if [ ! -f "$L" ]; then echo "R47 未启用：今日无评审记录（机制刚立）"; exit 0; fi
python3 - "$L" "$D" <<'PY'
import json,sys
l,d=sys.argv[1],sys.argv[2]
rows=[json.loads(x) for x in open(l) if x.strip()]
today=[r for r in rows if str(r.get('ts','')).startswith(d) and not str(r.get('file','')).startswith('/tmp')]
if not today:
    print('R47 绿：今日无正式评审（不适用）'); raise SystemExit(0)
inv=sum(1 for r in today if r.get('verdict')=='invalid')
rate=inv/len(today)
print('R47 %s：今日正式评审 %d 次，无效 %d 次（%.0f%%）' % ('绿' if rate<=0.3 else '红', len(today), inv, rate*100))
raise SystemExit(0 if rate<=0.3 else 1)
PY
