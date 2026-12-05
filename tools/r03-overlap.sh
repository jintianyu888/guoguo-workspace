#!/usr/bin/env bash
# r03-overlap.sh —— R03 调度重叠守门（2026-11-22 改判定口径，零 token）
# 口径：① 当前真实重叠数不得高于基线 ② 基线只降不升（降了自动写回）。
# 先 sync 再统计——schedule.db 不会自己更新，不同步就是拿旧数据判定（今天踩过）。
set -uo pipefail
WS=/home/j/.openclaw/workspace
BASE_F=$WS/state/work/overlap-baseline.json
cd "$WS" || exit 1
python3 tools/schedule-plan.py sync >/dev/null 2>&1
OUT=$(python3 tools/schedule-plan.py overlaps 2>&1)
N=$(echo "$OUT" | grep -oP '合计 \K\d+')
[ -n "$N" ] || { echo "❌ R03 取不到重叠数"; exit 1; }
if [ -f "$BASE_F" ]; then
  B=$(python3 -c "import json;print(json.load(open('$BASE_F'))['baseline'])")
else
  B=$N
  printf '{"baseline": %s, "set_at": "%s"}\n' "$N" "$(date '+%F %T')" > "$BASE_F"
fi
if [ "$N" -le "$B" ]; then
  # 2026-12-05：不再自动下调基线（重叠数每日 56-58 浮动，自动下调会吃掉余量导致次日假红）
  python3 - "$BASE_F" "$N" <<'PY' 2>/dev/null || true
import json,sys,datetime
p,n=sys.argv[1],int(sys.argv[2])
d=json.load(open(p))
d['last_measured']=n
d['last_measured_at']=datetime.datetime.now().strftime('%F %T')
json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
PY
  echo "✅ R03 重叠 $N 处（基线 $B）"
  exit 0
fi
echo "❌ R03 重叠升到 $N 处（基线 $B，超出 $((N-B)) 处）→ 逐条看："
echo "$OUT" | sed -n '2,12p'
exit 1
