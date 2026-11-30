#!/usr/bin/env bash
# backup-quiet-guard.sh v2.1 —— 三条自愈路径（2026-10-20 v4-pro+kimi 双模评审后补强）
# 路径1  ：账本有暂停残留但状态文件不在（pause 中途被打断）→ 立即按账本自愈恢复
# 路径1.5：账本有待恢复项且备份链进程已不在（pause 后 SIGKILL / resume 中途被杀）
#          → 立即恢复+告警。用「备份主进程在不在」区分正常静默与恢复中断，
#            正常备份期间（主进程在跑）绝不误恢复、不击穿静默。（评审共识必修项）
# 路径2  ：状态文件在，超 180 分钟未恢复 → 恢复并告警（兜底）
set -uo pipefail
WS=/home/j/.openclaw/workspace
# 2026-11-30 告警吞错整改（批次2）
NOTIFY_STRICT=1
. "$WS/tools/lib-notify-strict.sh"
STATE="$WS/state/backup-quiet/state.json"
LOG="$WS/state/work/backup-quiet-guard.log"
MARKER="$WS/state/work/backup-quiet-guard.last"
touch "$MARKER"   # 心跳：marker 的 mtime = 哨兵最近一次运行时间（哨兵存活可观测）

# 备份链是否仍在跑（匹配词刻意避开 backup-quiet-guard 自身，防 pgrep 误中）
backup_alive() {
  pgrep -f 'backup-quiet\.py (pause|resume)|backup-with-quiet\.sh|nas-push-archive|heartbeat-run' >/dev/null 2>&1
}

OUT=$(python3 "$WS/tools/backup-quiet.py" status 2>/dev/null || true)

# 路径1：中断残留自愈（不依赖状态文件）
if echo "$OUT" | grep -q "中断残留"; then
  _rrc=0; R=$(python3 "$WS/tools/backup-quiet.py" resume 2>&1) || _rrc=$?
  echo "[$(date '+%F %T')] 账本残留自愈 rc=$_rrc: $R" >> "$LOG"
  NOTIFY_LENIENT=1 notify_strict say "⚠️ 备份静默账本发现中断残留，已自动恢复定时任务（rc=$_rrc）：$R" 40 || echo "[$(date '+%F %T')] WARN 通知投递失败 rc=$?（state/work/notify-callsite-fail.jsonl）" >> "$LOG"
  exit 0
fi

# 路径1.5：有待恢复项且备份链进程已退出 → 立即自愈（消除原 180 分钟盲区）
if echo "$OUT" | grep -Eq '账本待恢复: [1-9]' && ! backup_alive; then
  _rrc=0; R=$(python3 "$WS/tools/backup-quiet.py" resume 2>&1) || _rrc=$?
  echo "[$(date '+%F %T')] 待恢复残留+备份进程已退出，自愈 rc=$_rrc: $R" >> "$LOG"
  NOTIFY_LENIENT=1 notify_strict say "⚠️ 备份静默有未恢复任务且备份进程已退出，已自动恢复（rc=$_rrc）：$R" 40 || echo "[$(date '+%F %T')] WARN 通知投递失败 rc=$?" >> "$LOG"
  exit 0
fi

# 路径2：超时恢复（兜底；备份卡死挂住时也兜）
[ -f "$STATE" ] || exit 0
AGE=$(python3 -c "import json,datetime;d=json.load(open('$STATE'));print(int((datetime.datetime.now()-datetime.datetime.fromisoformat(d['paused_at'])).total_seconds()/60))" 2>/dev/null || echo 0)
if [ "$AGE" -gt 180 ]; then
  _rrc=0; python3 "$WS/tools/backup-quiet.py" resume >> "$LOG" 2>&1 || _rrc=$?
  if [ "$_rrc" != "0" ]; then
    echo "[$(date '+%F %T')] ✗ 超时 ${AGE} 分钟，恢复失败 rc=$_rrc" >> "$LOG"
    notify_strict alert "❌ 备份静默 ${AGE} 分钟，自动恢复失败 rc=$_rrc，需人工看 state/work/backup-quiet-guard.log" 40 || echo "[$(date '+%F %T')] WARN 告警投递失败 rc=$?" >> "$LOG"
    exit 4
  fi
  NOTIFY_LENIENT=1 notify_strict say "⚠️ 备份静默已持续 ${AGE} 分钟，已自动恢复全部定时任务（备份可能异常退出）" 40 || echo "[$(date '+%F %T')] WARN 通知投递失败 rc=$?" >> "$LOG"
  echo "[$(date '+%F %T')] 超时 ${AGE} 分钟，已自动恢复" >> "$LOG"
fi
# 路径3：累计静默超 360 分钟（state.json 每轮备份会被重写，180 分钟判定可能被重置）
OLD=$(python3 "$WS/tools/quiet-oldest.py" 2>/dev/null || echo 0)
if [ "$OLD" -gt 360 ]; then
  _rrc=0; python3 "$WS/tools/backup-quiet.py" resume >> "$LOG" 2>&1 || _rrc=$?
  if [ "$_rrc" != "0" ]; then
    echo "[$(date '+%F %T')] ✗ 路径3 累计静默 $OLD 分钟，恢复失败 rc=$_rrc" >> "$LOG"
    notify_strict alert "❌ 定时任务已静默 $OLD 分钟（>6h），强制恢复失败 rc=$_rrc，备份链可能严重卡死" 40 || echo "[$(date '+%F %T')] WARN 告警投递失败 rc=$?" >> "$LOG"
    exit 4
  fi
  NOTIFY_LENIENT=1 notify_strict say "⚠️ 定时任务已静默 $OLD 分钟（>6h），已强制恢复；检查备份链是否卡住" 40 || echo "[$(date '+%F %T')] WARN 通知投递失败 rc=$?" >> "$LOG"
  echo "[$(date '+%F %T')] 路径3 累计静默 $OLD 分钟，已强制恢复" >> "$LOG"
fi
exit 0
