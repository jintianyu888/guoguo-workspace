#!/bin/bash
# ollama-import-chain.sh v1.0 (2026-12-07) —— 等 A 端 blob 下完 → 触发 B 端导入 → 验证 tags → 通报
set -u
W=/home/j/.openclaw/workspace
LOG=$W/state/work/ollama-import.log
echo "=== $(date '+%F %T') chain start" >> $LOG
for i in $(seq 1 240); do
  st=$(systemctl --user is-active ollama-dl-qwen4.service 2>/dev/null)
  if [ "$st" = "inactive" ] || [ "$st" = "failed" ]; then break; fi
  sleep 60
done
echo "$(date '+%F %T') dl unit -> $st" >> $LOG
ls -l /mnt/b/in/ollama-import/blobs | tail -5 >> $LOG 2>&1
if [ -f /mnt/b/in/ollama-import/manifest.json ]; then
  echo "$(date '+%F %T') dispatching import job" >> $LOG
  printf '%s' '{"script":"b-ollama-import.ps1","args":"","timeout":1800}' > /mnt/b/in/jobs/$(date +%Y%m%d-%H%M%S)-ollama-import.job
  for j in $(seq 1 40); do
    sleep 30
    if grep -q DONE /mnt/b/out/ollama-import-b.txt 2>/dev/null; then break; fi
  done
  tail -12 /mnt/b/out/ollama-import-b.txt 2>/dev/null | tr -d '\r' >> $LOG
  if timeout 15 curl -s http://192.168.1.107:11434/api/tags | grep -q 'qwen4:35b-a3b'; then
    bash $W/tools/notify.sh "✅ qwen4:35b-a3b 已导入 B 机并可见（A 下载→共享→本地 move），待模型管家跑评测" >/dev/null 2>&1
    echo "$(date '+%F %T') import OK" >> $LOG
  else
    bash $W/tools/notify.sh "⚠️ qwen4:35b-a3b 导入未成功，看 state/work/ollama-import.log 与 D:\\video\\out\\ollama-import-b.txt" >/dev/null 2>&1
    echo "$(date '+%F %T') import FAILED" >> $LOG
  fi
else
  bash $W/tools/notify.sh "⚠️ qwen4 下载未产出 manifest，ollama-import.log 见详情" >/dev/null 2>&1
fi
