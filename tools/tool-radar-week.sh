#!/usr/bin/env bash
# tool-radar-week.sh — 每周工具雷达汇总（零 token），推飞书一条
set -u
WS="$(cd "$(dirname "$0")/.." && pwd)"
ST="$WS/state/tool-radar"
REP="$ST/weekly.md"
python3 - "$ST" "$REP" <<'PY'
import json, os, sys, datetime
st, rep = sys.argv[1], sys.argv[2]
cut = (datetime.datetime.now() - datetime.timedelta(days=7)).isoformat()
items = []
p = os.path.join(st, "items.jsonl")
if os.path.exists(p):
    for line in open(p, encoding="utf-8"):
        try: it = json.loads(line)
        except Exception: continue
        if it.get("seen", "") >= cut: items.append(it)
seen = set(); uniq = []
for it in sorted(items, key=lambda x: -x.get("score", 0)):
    if it["url"] in seen: continue
    seen.add(it["url"]); uniq.append(it)
tests = sorted(os.listdir(os.path.join(st, "tests"))) if os.path.isdir(os.path.join(st, "tests")) else []
with open(rep, "w", encoding="utf-8") as fh:
    fh.write(f"# 工具雷达周报 {datetime.date.today()}\n\n")
    fh.write(f"本周新候选 {len(uniq)} 个，已试装 {len(tests)} 个\n\n")
    for it in uniq[:10]:
        st2 = f"★{it['stars']}" if it.get("stars") else f"{it.get('points')}pts"
        fh.write(f"- [{it['score']}] {it['title']} ｜ {st2} ｜ {','.join(it.get('lines') or [])}\n  {it['url']}\n")
    if tests:
        fh.write("\n已试装报告：\n")
        for t in tests: fh.write(f"- {t}\n")
print(f"WEEK_OK {len(uniq)} candidates {len(tests)} tests")
PY
TOP=$(grep -m3 '^- [' "$REP" 2>/dev/null | sed 's/ ｜ / /g' | cut -c1-80 | tr '\n' ';')
CNT=$(grep -c '^- [' "$REP" 2>/dev/null || echo 0)
bash "$WS/tools/notify.sh" "【工具雷达周报】本周新候选 $(head -3 "$REP" | grep -o '新候选 [0-9]*' | head -1) ｜ 待测清单见 state/tool-radar/weekly.md ｜ 高分：$TOP" >/dev/null 2>&1 || true
echo "REPORT $REP"
