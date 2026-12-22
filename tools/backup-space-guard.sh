#!/bin/bash
# 备份空间闸门 v1（2026-12-02）
# 背景：12-01/12-02 NAS 99% 满，新归档无处落，备份链断档两天无预警。
# 规则：每个备份盘可用空间 < 1.2×最新归档大小 → 预警；< 0.6× → 紧急。
#       NAS 低于阈值时，先按保留策略清理"别处有同尺寸副本"的旧归档，再复测。
set -u
W=/home/j/.openclaw/workspace
ST=$W/state/work
LOG=$ST/backup-space-guard.log
JSON=$ST/backup-space.jsonl
mkdir -p "$ST"
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# 最新归档大小（字节），以 X 为准，退 E/H
sz=$(ls -1t /mnt/x/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | head -1)
[ -z "$sz" ] && sz=$(ls -1t /mnt/e/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | head -1)
if [ -z "$sz" ]; then say "找不到归档样本，跳过"; exit 0; fi
SZ=$(stat -c %s "$sz")
SZ_GB=$((SZ/1024/1024/1024))
say "样本归档 $(basename "$sz") = ${SZ_GB}G"

WARN=$((SZ*12/10)); CRIT=$((SZ*6/10))
ALERT=0; MSG=""

# 2026-12-22 主公令「机制更新，别总让我去清」：任一盘使用率>=90%（P0 水位）→ 自动清 _trash。
# 只删带「同尺寸 + 同 SHA256」>=2 份副本的归档（archive-trash-purge.py --auto 内置校验）。
p0=0
for t in x d e h nas; do
  p=/mnt/$t; [ -d "$p" ] || continue
  pct=$(df -Pk "$p" 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5}')
  freeb=$(df -B1 --output=avail "$p" 2>/dev/null | tail -1)
  # 2026-12-22 秘书审查采纳：% 高 + 绝对余量也低于 WARN(1.2×归档) 才自动清
  [ "${pct:-0}" -ge 90 ] && [ "${freeb:-0}" -lt "$WARN" ] && p0=1
done
if [ "$p0" = "1" ]; then
  say "P0 水位：自动清 _trash（凭 SHA256 证据，不等主公）"
  timeout 600 /usr/bin/python3 "$W/tools/archive-trash-purge.py" --apply --auto >>"$W/state/backup/archive-purge.log" 2>&1 || true
fi

nas_free_gb(){ df -B1 --output=avail /mnt/nas 2>/dev/null | tail -1; }

# NAS 保留清理：只删"X/E/H 有同名同尺寸副本"的归档
prune_nas(){
  local free=$(nas_free_gb)
  [ -z "$free" ] && return
  for f in $(ls -1t /mnt/nas/archive/jinyu/openclaw-archives/*openclaw-backup.tar.gz 2>/dev/null | tail -n +3); do
    b=$(basename "$f"); s=$(stat -c %s "$f")
    ok=0
    for d in x e h; do
      for c in /mnt/$d/openclaw-backups/"$b"; do
        [ -f "$c" ] && [ "$(stat -c %s "$c")" = "$s" ] && ok=1
      done
    done
    if [ "$ok" = "1" ]; then
      say "NAS 清理（别处有副本）: $b ${s}字节"
      mkdir -p /mnt/nas/archive/jinyu/openclaw-archives/_trash/$(date +%Y%m%d-%H%M)
      mv "$f" /mnt/nas/archive/jinyu/openclaw-archives/_trash/$(date +%Y%m%d-%H%M)/ 2>/dev/null
      free=$(nas_free_gb)
      [ "$free" -gt "$CRIT" ] && break
    fi
  done
}

for t in x d e h nas; do
  if [ "$t" = "nas" ]; then p=/mnt/nas; else p=/mnt/$t; fi
  [ -d "$p" ] || continue
  free=$(df -B1 --output=avail "$p" 2>/dev/null | tail -1)
  [ -z "$free" ] && continue
  # NAS 侧先尝试按策略腾地方
  if [ "$t" = "nas" ] && [ "$free" -lt "$WARN" ]; then
    prune_nas
    free=$(df -B1 --output=avail "$p" 2>/dev/null | tail -1)
  fi
  st=ok
  if [ "$free" -lt "$CRIT" ]; then st=critical; ALERT=1; MSG="$MSG $t=${free}字节(紧急)"
  elif [ "$free" -lt "$WARN" ]; then st=warn; ALERT=1; MSG="$MSG $t=${free}字节(偏低)"; fi
  echo "{\"ts\":\"$(date '+%F %T')\",\"disk\":\"$t\",\"free\":$free,\"need\":$WARN,\"state\":\"$st\"}" >> "$JSON"
  say "$t free=${free} need=${WARN} -> $st"
done

if [ "$ALERT" = "1" ]; then
  last=$(cat "$ST/.space-guard-last" 2>/dev/null || echo 0)
  now=$(date +%s)
  if [ $((now-last)) -gt 21600 ]; then
    bash "$W/tools/notify.sh" --alert "【备份空间】归档 ${SZ_GB}G，空间不足：$MSG；已尝试按策略清理 NAS，详见 $LOG" >/dev/null 2>&1
    echo "$now" > "$ST/.space-guard-last"
  fi
fi
exit 0

