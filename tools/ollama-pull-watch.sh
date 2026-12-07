#!/bin/bash
# ollama-pull-watch.sh v1.0 (2026-12-07) —— 等 B 机 qwen4:35b-a3b 拉完，跑一轮冒烟，结果落 state/work 并通报
set -u
W=/home/j/.openclaw/workspace
M="${1:-qwen4:35b-a3b}"
OUT="$W/state/work/ollama-watch-$M.log"
tr() { echo "$("$@" 2>&1 | tr -d '\r')"; }
for i in $(seq 1 120); do
  names=$(timeout 10 curl -s http://192.168.1.107:11434/api/tags | python3 -c 'import sys,json;print("\n".join(m["name"] for m in json.load(sys.stdin).get("models",[])))' 2>/dev/null)
  if echo "$names" | grep -qx "$M"; then
    echo "$(date '+%F %T') model present" >> "$OUT"
    # 冒烟：一句话生成 + 计时
    t0=$(date +%s.%N)
    resp=$(timeout 300 curl -s -X POST http://192.168.1.107:11434/api/generate -d '{"model":"'"$M"'","prompt":"用中文说三句话介绍你自己","stream":false,"options":{"num_predict":120}}')
    t1=$(date +%s.%N)
    echo "$resp" > "$W/state/work/ollama-smoke-$M.json"
    el=$(python3 -c "print(round($t1-$t0,1))")
    ec=$(echo "$resp" | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('eval_count'),d.get('eval_duration'))" 2>/dev/null)
    txt=$(echo "$resp" | python3 -c "import sys,json;print(json.load(sys.stdin).get('response','')[:120].replace(chr(10),' '))" 2>/dev/null)
    line="✅ $M 拉取完成并跑通｜总耗时 ${el}s｜tokens/dur=$ec｜输出：$txt"
    echo "$(date '+%F %T') $line" >> "$OUT"
    bash "$W/tools/notify.sh" "$line" >/dev/null 2>&1
    exit 0
  fi
  sleep 90
done
echo "$(date '+%F %T') timeout 3h, model not present" >> "$OUT"
bash "$W/tools/notify.sh" "⚠️ $M 3 小时未拉完，去看 state/work/model-pull-qwen4.log" >/dev/null 2>&1
