#!/bin/bash
# NAS 未知占用哨兵 v1（2026-12-03）
# 背景：2026-12-03 发现 NAS 5.3T 卷 99% 满，其中 4.2T 是 Synology Drive 的
#       @synologydrive/@sync/repo（Drive 曾把备份目录吸进去同步），备份链因此断档三天。
#       原有空间闸门只看「可用空间低于 1.2x 归档」，能报快满了，但报不出是谁吃掉的。
# 规则：卷已用 - 已知目录占用 > 300G 就告警「NAS 有未知占用」。
# 零 token，定时器 oc-nas-unknown.timer 每 6 小时跑一次。
set -u
W=/home/j/.openclaw/workspace
ST=$W/state/work
LOG=$ST/nas-unknown-usage.log
JSON=$ST/nas-unknown-usage.jsonl
mkdir -p "$ST"
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

MOUNT=/mnt/nas
WARN=$((300*1024*1024*1024))
CRIT=$((1024*1024*1024*1024))

if ! mountpoint -q "$MOUNT" 2>/dev/null; then say "NAS 未挂载，跳过"; exit 0; fi

used=$(df -B1 --output=used "$MOUNT" 2>/dev/null | tail -1)
total=$(df -B1 --output=size "$MOUNT" 2>/dev/null | tail -1)
if [ -z "$used" ] || [ -z "$total" ]; then say "df 读取失败"; exit 0; fi

known=0
for d in archive backup Photos openclaw-inbox meta hash-verify quota-meta trash; do
  [ -d "$MOUNT/$d" ] || continue
  s=$(du -sb "$MOUNT/$d" 2>/dev/null | awk '{print $1}')
  if [ -n "$s" ]; then known=$((known+s)); fi
done

unknown=$((used-known))
gb(){ echo $(( $1/1024/1024/1024 )); }
used_gb=$(gb $used); known_gb=$(gb $known); unk_gb=$(gb $unknown)
pct=$(( used*100/total ))

state=ok; ALERT=0
if [ "$unknown" -ge "$CRIT" ]; then state=critical; ALERT=1
elif [ "$unknown" -ge "$WARN" ]; then state=warn; ALERT=1; fi

ts=$(date '+%F %T')
echo "{\"ts\":\"$ts\",\"used_gb\":$used_gb,\"known_gb\":$known_gb,\"unknown_gb\":$unk_gb,\"pct\":$pct,\"state\":\"$state\"}" >> "$JSON"
say "已用 $used_gb G ($pct%) 已知 $known_gb G 未知 $unk_gb G -> $state"

if [ "$ALERT" = "1" ]; then
  last=$(cat "$ST/.nas-unknown-last" 2>/dev/null || echo 0)
  now=$(date +%s)
  if [ $((now-last)) -gt 43200 ]; then
    bash "$W/tools/notify.sh" --alert "【NAS 未知占用】卷已用 $used_gb G ($pct%)，已知备份目录 $known_gb G，未知 $unk_gb G。多半是套件占了隐藏目录（Drive/Photos/虚拟化）。去 DSM -> 存储管理器 -> 使用详情 核对。日志 $LOG" >/dev/null 2>&1
    echo "$now" > "$ST/.nas-unknown-last"
  fi
fi
exit 0
