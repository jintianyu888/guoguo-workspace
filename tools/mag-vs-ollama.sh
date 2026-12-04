#!/usr/bin/env bash
# mag-vs-ollama.sh — Magnitude 与 ollama 同权重 A/B（tok/s）
set -u
W=/home/j/.openclaw/workspace
MKEY=$(cat "$W/state/work/.magkey" 2>/dev/null)
MURL=http://172.18.240.1:10100/inference/v1
OURL=http://127.0.0.1:11434/v1/chat/completions
PROMPT='用中文写一段约150字的产品介绍，主题是把家里的旧照片整理成电子相册。'
MDIR=/mnt/c/Users/J/.magnitude
WAIT=${1:-3600}
echo "[$(date +%T)] wait for model ready (max ${WAIT}s)"
MID=''
for i in $(seq 1 $((WAIT/20))); do
  B=$(curl -s -m 8 -H "Authorization: Bearer $MKEY" $MURL/models)
  MID=$(printf '%s' "$B" | python3 -c "import sys,json;d=json.load(sys.stdin);print((d.get('data') or [{}])[0].get('id',''))" 2>/dev/null)
  [ -n "$MID" ] && break
  sleep 20
done
if [ -z "$MID" ]; then echo 'MODEL_NOT_READY'; bash $W/tools/notify.sh 'Magnitude 实测：模型下载 1 小时未完成，先暂停' >/dev/null 2>&1; exit 3; fi
echo "[$(date +%T)] model=$MID"
GGUF=$(find "$MDIR" -name '*.gguf' -size +1G 2>/dev/null | head -1)
echo "gguf=$GGUF"
BENCH(){ # $1=url $2=label $3=auth
  local tot=0 n=0
  for k in 1 2 3; do
    R=$(curl -s -m 180 -H 'Content-Type: application/json' ${3:+-H "Authorization: Bearer $MKEY"} \
        -d "{\"model\":\"$4\",\"messages\":[{\"role\":\"user\",\"content\":\"$PROMPT\"}],\"max_tokens\":200,\"temperature\":0}" "$1" \
        -w '\nTIME=%{time_total}')
    CT=$(printf '%s' "$R" | python3 -c "import sys,json;t=sys.stdin.read();import re;m=re.search(r'TIME=([0-9.]+)',t);j=json.loads(t[:t.rindex('TIME=')]);print(j.get('usage',{}).get('completion_tokens',0),m.group(1) if m else 0)" 2>/dev/null)
    T=$(printf '%s' "$CT" | awk '{print $1}'); S=$(printf '%s' "$CT" | awk '{print $2}')
    if [ -n "$T" ] && [ "$T" != "0" ]; then
      RATE=$(python3 -c "print(round($T/$S,1))" 2>/dev/null)
      echo "  $2 run$k: ${T} tok / ${S}s = ${RATE} tok/s"
      tot=$(python3 -c "print($tot+$RATE)"); n=$((n+1))
    else echo "  $2 run$k: FAIL"; fi
  done
  [ $n -gt 0 ] && python3 -c "print(round($tot/$n,1))" || echo 0
}
echo '[bench] magnitude'
MR=$(BENCH $MURL/inference/v1/chat/completions magnitude auth "$MID" 2>/dev/null)
MR=$(BENCH $MURL/chat/completions magnitude auth "$MID")
echo '[bench] ollama(import same gguf)'
OR=0
if [ -n "$GGUF" ]; then
  printf 'FROM %s\n' "$GGUF" > /tmp/Modelfile.mag
  ollama create magqwen -f /tmp/Modelfile.mag >/tmp/ollama-create.log 2>&1 && OR=$(BENCH $OURL ollama no '' magqwen) || echo '  ollama import failed'
fi
TS=$(date +%Y%m%d-%H%M%S)
OUT=$W/state/reports/mag-vs-ollama-$TS.md
{ echo "# Magnitude vs ollama 同权重 A/B · $TS"; echo; echo "model: $MID"; echo "gguf: $GGUF"; echo; echo "- Magnitude 平均 ${MR} tok/s"; echo "- ollama 平均 ${OR} tok/s"; echo; python3 -c "m=$MR;o=$OR;print('**提升 %+.0f%%**' % ((m/o-1)*100) if o>0 else 'ollama 基线缺失，无法比较')"; } > $OUT
cat $OUT
bash $W/tools/notify.sh "Magnitude 实测完成：Magnitude ${MR} tok/s vs ollama ${OR} tok/s（同 GGUF）。报告 $OUT" >/dev/null 2>&1 || true
