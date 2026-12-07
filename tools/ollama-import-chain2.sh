#!/bin/bash
# ollama-import-chain2.sh v1.0 —— qwen4 链结束后自动处理 inkling-2-mini（19GB，B 更跑得动）
set -u
W=/home/j/.openclaw/workspace
LOG=$W/state/work/ollama-import.log
for i in $(seq 1 300); do
  st=$(systemctl --user is-active ollama-import-chain.service 2>/dev/null)
  if [ "$st" = "inactive" ] || [ "$st" = "failed" ]; then break; fi
  sleep 60
done
echo "=== $(date '+%F %T') chain2 start (inkling)" >> $LOG
systemd-run --user --unit=ollama-dl-inkling --collect /bin/bash $W/tools/ollama-import-dl.sh inkling-2-mini:26b-a5b-iq4_NL /mnt/b/in/ollama-import2
for i in $(seq 1 240); do
  st=$(systemctl --user is-active ollama-dl-inkling.service 2>/dev/null)
  if [ "$st" = "inactive" ] || [ "$st" = "failed" ]; then break; fi
  sleep 60
done
echo "$(date '+%F %T') inkling dl -> $st" >> $LOG
if [ -f /mnt/b/in/ollama-import2/manifest.json ]; then
  python3 - <<'PY'
import json,time
spec={'script':'b-ollama-import2.ps1','args':"-Repo 'library/inkling-2-mini' -Ver '26b-a5b-iq4_NL'",'timeout':1800}
open('/mnt/b/in/jobs/%s-inkling-import.job'%time.strftime('%Y%m%d-%H%M%S'),'w').write(json.dumps(spec))
PY
  for j in $(seq 1 40); do sleep 30; grep -q DONE /mnt/b/out/ollama-import-b.txt 2>/dev/null && break; done
  if timeout 15 curl -s http://192.168.1.107:11434/api/tags | grep -q 'inkling-2-mini'; then
    bash $W/tools/notify.sh "✅ inkling-2-mini:26b-a5b-iq4_NL 已导入 B 机（19GB，能跑）" >/dev/null 2>&1
  else
    bash $W/tools/notify.sh "⚠️ inkling 导入未成功，看 ollama-import.log" >/dev/null 2>&1
  fi
fi
