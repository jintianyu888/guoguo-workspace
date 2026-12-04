#!/usr/bin/env bash
# 检查 B 机 Magnitude 基准结果是否出现（零 token，每 10 分钟）
set -u
W=/home/j/.openclaw/workspace
F=/mnt/b/out/mag-bench.json
HB=/mnt/b/out/worker-heartbeat.txt
if [ -f "$HB" ] && [ ! -f $W/state/work/.bworker-seen ]; then
  bash $W/tools/notify.sh "B机驻留工人已上线：$(cat "$HB")" >/dev/null 2>&1 || true
  touch $W/state/work/.bworker-seen
fi
if [ -f /mnt/b/out/jobs/001-selftest.log ] && [ ! -f $W/state/work/.bselftest-seen ]; then
  cp /mnt/b/out/jobs/001-selftest.log $W/state/work/b-selftest.log 2>/dev/null
  grep -q SELFTEST_OK /mnt/b/out/jobs/001-selftest.log && R=OK || R=FAIL
  bash $W/tools/notify.sh "B机工人自检 $R，详见 state/work/b-selftest.log" >/dev/null 2>&1 || true
  touch $W/state/work/.bselftest-seen
fi

[ -f "$F" ] || exit 0
if grep -q 'MODEL_NOT_READY' "$F" 2>/dev/null; then
  [ -f $W/state/work/.magb-notified ] && exit 0
  bash $W/tools/notify.sh "B机 Magnitude：模型没下完（MODEL_NOT_READY），详见 /mnt/b/in/mag-setup.log" >/dev/null 2>&1 || true
  touch $W/state/work/.magb-notified; exit 0
fi
[ -f $W/state/work/.magb-done ] && exit 0
AVG=$(python3 -c "import json;print(json.load(open('$F')).get('avg_tok_s','?'))" 2>/dev/null)
bash $W/tools/notify.sh "B机 Magnitude 基准完成：平均 ${AVG} tok/s（Qwen3.5-4B Q8）。报告 /mnt/b/out/mag-bench.json" >/dev/null 2>&1 || true
cp "$F" $W/state/reports/mag-bench-B-$(date +%Y%m%d-%H%M%S).json 2>/dev/null || true
touch $W/state/work/.magb-done
