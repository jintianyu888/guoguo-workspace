#!/usr/bin/env bash
# lib-notify-strict.sh — 告警投递不吞错（2026-11-30 批次2 · 主公 10-28 十三条拆解 #0）
#
# 背景：notify.sh 自身已有 STRICT/退出码/失败账，但调用点普遍 `... || true`，
#       投递失败被静默吞掉，运维看到"已通知"其实是假绿。
# 用法（脚本内 source 后调用）：
#   notify_strict alert "文本" [超时秒]   # 告警类，失败返回非 0
#   notify_strict say   "文本" [超时秒]   # 普通通告，失败返回非 0
# 返回：0 已投递；非 0 = notify.sh 的失败码（默认 3）
# 副作用：失败时追加 state/work/notify-callsite-fail.jsonl（调用点级），
#         notify.sh 自身还会写 state/work/notify-fail.jsonl（投递层），两处可互相对账。
set -u

NOTIFY_STRICT=1
export NOTIFY_STRICT

notify_strict(){
  local mode="$1"; shift
  local txt="${1:-}" to="${2:-60}"
  local w="${WORKSPACE_DIR:-/home/j/.openclaw/workspace}"
  local rc=0
  local -a args=()
  [ "$mode" = alert ] && args=(--alert)
  NOTIFY_STRICT=1 NOTIFY_LENIENT="${NOTIFY_LENIENT:-0}" timeout "$to" bash "$w/tools/notify.sh" "${args[@]}" "$txt" </dev/null >/dev/null 2>&1 || rc=$?
  if [ "$rc" != 0 ]; then
    mkdir -p "$w/state/work" 2>/dev/null
    printf '{"ts":"%s","script":"%s","mode":"%s","rc":%s,"text":"%s"}\n' \
      "$(date '+%F %T')" "$(basename "${0:-?}")" "$mode" "$rc" \
      "$(printf '%s' "$txt" | head -c 200 | tr '"' "'" | tr '\n' ' ')" \
      >> "$w/state/work/notify-callsite-fail.jsonl" 2>/dev/null
  fi
  return "$rc"
}
