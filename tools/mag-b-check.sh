#!/usr/bin/env bash
W=/home/j/.openclaw/workspace
O=/mnt/b/out
P=$O/mag-pull.log; L=$O/mag-list.txt; J=$O/jobs
msg=""
if [ -f $O/mag-bench.json ]; then msg="B机 Magnitude 基准完成";
elif [ -f $L ] && grep -qi 'ready\|installed' $L 2>/dev/null; then msg="B机 Magnitude 模型已就绪，可跑基准";
else msg="B机 Magnitude 仍卡在服务启动/拉取（pull.log $(stat -c %s $P 2>/dev/null || echo 0) 字节），诊断日志在 out/diag"; fi
bash $W/tools/notify.sh "$msg" >/dev/null 2>&1 || true
echo "$msg" >> $W/state/work/mag-b-status.log
