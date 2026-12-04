#!/usr/bin/env bash
# 在 B 机执行脚本（走共享盘文件队列，零 token）
# 用法：tools/b-run.sh <本地.ps1|已在 in/cmd 的脚本名> [参数...]
set -u
SHARE=/mnt/b
W=/home/j/.openclaw/workspace
[ -d "$SHARE/in/jobs" ] || { echo "B 共享盘不可用：$SHARE/in/jobs 不存在"; exit 2; }
src="${1:?用法: b-run.sh <script> [args...]}"; shift || true
args="$*"
base=$(basename "$src")
[ -f "$src" ] && cp "$src" "$SHARE/in/cmd/$base"
id=$(date +%Y%m%d-%H%M%S)-$$
printf '{"script":"%s","args":"%s"}' "$base" "$args" > "$SHARE/in/jobs/$id.job"
echo "JOB $id -> $base $args"
for i in $(seq 1 300); do [ -f "$SHARE/out/jobs/$id.log" ] && break; sleep 2; done
for i in $(seq 1 300); do tail -1 "$SHARE/out/jobs/$id.log" 2>/dev/null | grep -q '^END' && break; sleep 2; done
# 把结果抄回 A 机留证
cp "$SHARE/out/jobs/$id.log" "$W/state/work/b-job-$id.log" 2>/dev/null || true
cat "$SHARE/out/jobs/$id.log" 2>/dev/null || echo "NO_LOG（工人可能没在跑：看 $SHARE/out/worker-heartbeat.txt）"
