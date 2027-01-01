#!/usr/bin/env bash
# pkg-upgrade-nightly.sh v1.0 (2026-12-10) —— 每晚 03:40（备份完成后）跑升级流程
# 阶段：1 评估必要性 2 兼容性预审 3 分组归集（= pkg-upgrade-plan.py，只读）
#       5 执行自动批次 6 冒烟 7 收口（apply 内部完成）
# 待批批次不在这里跑，留给白天半价窗。
# 用法: pkg-upgrade-nightly.sh [--dry]
set -uo pipefail
W=/home/j/.openclaw/workspace
OUT=$W/state/work/pkgup
LOG=$OUT/nightly.log
mkdir -p "$OUT"
exec >>"$LOG" 2>&1
DRY=0
if [ $# -ge 1 ] && [ "$1" = "--dry" ]; then DRY=1; fi
say(){ echo "[$(date '+%F %T')] $*"; }

HH=$(date +%H%M)
if [ "$HH" -ge 0400 ] && [ "$HH" -le 0605 ]; then say "静默窗内，跳过"; exit 0; fi
DOM=$(date +%d)
for i in $(seq 1 30); do
  if pgrep -af 'backup-main|daily-backup|full-backup' >/dev/null 2>&1; then
    say "备份在跑，等 60s（第 $i 次）"; sleep 60
  else break; fi
done

say "===== 开始（dry=$DRY）====="
if [ "$(date +%Y%m%d)" -ge 20270201 ]; then
  say "#1130 复核期已到"
  if [ ! -f "$OUT/expired-$(date +%F)" ]; then
    timeout 60 bash "$W/tools/notify.sh" "#1130 复核期已到，请复核止血措施" </dev/null || true
    touch "$OUT/expired-$(date +%F)"
  fi
fi
timeout 300 python3 "$W/tools/pkg-upgrade-plan.py" --quiet || { say "计划生成失败"; exit 1; }
[ -f "$OUT/plan-latest.json" ] || { say "无计划文件"; exit 1; }

python3 - "$OUT/plan-latest.json" > "$OUT/batches.txt" <<'PYEOF'
import json,sys
p=json.load(open(sys.argv[1]))
for b in p.get("auto",[]): print("AUTO\t%s\t%s" % (b["venv"], b["name"]))
print("COUNT\t%d\t%d" % (len(p.get("auto",[])), len(p.get("manual",[]))))
PYEOF
AUTO_N=$(awk -F'\t' '$1=="COUNT"{print $2}' "$OUT/batches.txt")
MAN_N=$(awk -F'\t' '$1=="COUNT"{print $3}' "$OUT/batches.txt")
say "自动批次 $AUTO_N / 待批批次 $MAN_N"

if [ "$DOM" = "01" ]; then say "每月1日只出计划（03:05 WSL 镜像），不安装"; AUTO_N=0; fi
if [ "$DRY" = "1" ]; then say "dry-run：不安装（跳过计数不计算）"; exit 0; fi
SKIP_N=0
if [ "$AUTO_N" -gt 0 ]; then
  while IFS=$'\t' read -r k v b; do
    [ "$k" = "AUTO" ] || continue
    # #1130 stopgap，2027-02-01 前复核，负责人 work
    if [ "$v" = "asr" ] || [ "$v" = "embed" ]; then
      say "跳过 $v/$b（#1130 止血：asr/embed 自动升级停用，留人工处理）"
      if ! printf '%s\tvenv=%s\tbatch=%s\tmode=auto-skip\treason=1130\n' "$(date '+%F %T %z')" "$v" "$b" >> "$OUT/blocked-1130.log"; then
        echo "WARN: blocked-1130.log 写入失败" >&2
      fi
      SKIP_N=$((SKIP_N+1))
      continue
    fi
    say "执行 $v/$b"
    rc=0
    bash "$W/tools/pkg-upgrade-apply.sh" --venv "$v" --batch "$b" </dev/null || rc=$?
    if [ "$rc" -eq 6 ]; then
      if ! printf '%s\tvenv=%s\tbatch=%s\tmode=auto-rc6\treason=1130\n' "$(date '+%F %T %z')" "$v" "$b" >> "$OUT/blocked-1130.log"; then
        echo "WARN: blocked-1130.log 写入失败" >&2
      fi
      SKIP_N=$((SKIP_N+1))
      say "$v/$b 已停用（rc=6，#1130 止血：自动升级停用）"
      continue
    fi
    if [ "$rc" -ne 0 ]; then
      say "$v/$b 失败 rc=$rc"
      timeout 60 bash "$W/tools/notify.sh" --alert "依赖升级失败（$v/$b rc=$rc），请查 state/work/pkgup/ 日志" </dev/null || true
      exit "$rc"
    fi
  done < "$OUT/batches.txt"
  if [ "$SKIP_N" -gt 0 ]; then say "已跳过 asr/embed 自动批次 $SKIP_N 个（#1130 止血）"; fi
fi

if [ "$MAN_N" -gt 0 ]; then
  say "有 $MAN_N 个待批批次，等白天半价窗"
  if [ ! -f "$OUT/notified-$(date +%F)" ]; then
    NOTIFY_IMPORTANT=1 timeout 60 bash "$W/tools/notify.sh" "依赖升级：自动 $((AUTO_N-SKIP_N)) 批完成；$MAN_N 批待果果半价窗审核执行（详见 state/work/pkgup/plan-latest.md）" </dev/null || true
    touch "$OUT/notified-$(date +%F)"
  fi
fi
timeout 180 python3 "$W/tools/upgrade-report.py" --push >/dev/null 2>&1 || true
say "===== 结束 ====="
