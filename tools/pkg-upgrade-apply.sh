#!/usr/bin/env bash
# pkg-upgrade-apply.sh v1.1 (2026-12-10)
# 软件升级流程 第 5 阶段：按批次执行 = 快照 -> 安装(--no-deps) -> freeze diff 校验 -> 冒烟 -> 失败回滚
# 用法: pkg-upgrade-apply.sh --venv asr|embed --batch <批次名> [--dry-run] [--force]
# 回滚: pkg-upgrade-apply.sh --rollback <state/rollback/pkg/TS/venv>
# 退出码: 0 成功 / 2 参数或计划问题 / 3 失败已回滚 / 4 回滚失败需人工 / 5 需要批准 / 6 自动升级已停用(#1130)
set -uo pipefail
W=/home/j/.openclaw/workspace
MIRROR=https://mirrors.aliyun.com/pypi/simple/
TRUST=mirrors.aliyun.com
OUT=$W/state/work/pkgup
ROLL=$W/state/rollback/pkg
REC=$OUT/applied.jsonl

say() { echo "[$(date +%H:%M:%S)] $*"; }

record() { # venv batch result dir note
  mkdir -p "$OUT"
  python3 - "$REC" "$1" "$2" "$3" "$4" "$5" <<'PYEOF'
import json,sys,datetime
rec=sys.argv[1]
o={"at":datetime.datetime.now().isoformat(timespec="seconds"),"venv":sys.argv[2],
   "batch":sys.argv[3],"result":sys.argv[4],"dir":sys.argv[5],"note":sys.argv[6]}
with open(rec,"a") as f: f.write(json.dumps(o,ensure_ascii=False)+"\n")
PYEOF
}

restore() { # 从硬链接快照恢复；失败退回 pip 装回 freeze-before
  local D=$1 VD=$2 PIP=$3
  if [ -d "$D/venv.hl/bin" ]; then
    case "$VD" in "$W"/tools/asr-venv|"$W"/tools/embed-venv) ;; *) echo "拒绝恢复非法路径 $VD" >&2; return 1 ;; esac
    # 不硬删：先把当前树挪进隔离区（硬链接不占空间），再按快照重建
    mv "$VD" "$D/venv.replaced-$(date +%H%M%S)" || return 1
    cp -al "$D/venv.hl" "$VD" && return 0
  fi
  echo "无快照，按 freeze-before 回装" >&2
  env PIP_CONFIG_FILE=/dev/null "$PIP" install --no-deps -i "$MIRROR" --trusted-host "$TRUST" \
      --disable-pip-version-check -r "$D/freeze-before.txt" >> "$D/restore.log" 2>&1
}

VENV=""; BATCH=""; DRY=0; FORCE=0; RB=""
while [ $# -gt 0 ]; do
  case "$1" in
    --venv) VENV=$2; shift 2 ;;
    --batch) BATCH=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --force) FORCE=1; shift ;;
    --rollback) RB=$2; shift 2 ;;
    *) echo "未知参数 $1" >&2; exit 2 ;;
  esac
done
# 手动回滚：pkg-upgrade-apply.sh --rollback <state/rollback/pkg/TS/venv>
if [ -n "$RB" ]; then
  VV=$(basename "$RB")
  case "$VV" in asr|embed) ;; *) echo "回滚目录名必须是 asr 或 embed：$RB" >&2; exit 2 ;; esac
  VD=$W/tools/$VV-venv
  [ -d "$RB/venv.hl/bin" ] || { echo "该目录没有 venv.hl 快照" >&2; exit 2; }
  say "回滚 $VV 到 $RB"
  mv "$VD" "$RB/venv.replaced-$(date +%H%M%S)" || { echo "隔离旧树失败"; exit 4; }
  cp -al "$RB/venv.hl" "$VD" || { echo "从快照重建失败"; exit 4; }
  bash "$W/tools/pkg-smoke.sh" "$VV" || { record "$VV" "manual-rollback" "smoke_failed" "$RB" ""; exit 3; }
  record "$VV" "manual-rollback" "ok" "$RB" ""
  say "回滚完成并冒烟通过"
  exit 0
fi
[ -n "$VENV" ] && [ -n "$BATCH" ] || { echo "需要 --venv 与 --batch" >&2; exit 2; }
case "$VENV" in asr|embed) ;; *) echo "--venv 只能是 asr|embed" >&2; exit 2 ;; esac
VD=$W/tools/$VENV-venv
[ -d "$VD" ] || { echo "venv 不存在 $VD" >&2; exit 2; }

PLAN=$OUT/plan-latest.json
[ -f "$PLAN" ] || { echo "没有计划文件，先跑 pkg-upgrade-plan.py" >&2; exit 2; }
SEL=$(python3 - "$PLAN" "$VENV" "$BATCH" <<'PYEOF'
import json,sys
plan=json.load(open(sys.argv[1])); venv,batch=sys.argv[2],sys.argv[3]
for b in plan.get("batches",[]):
    if b["venv"]==venv and b["name"]==batch:
        print(b["policy"])
        for i in b["items"]: print("%s==%s|%s" % (i["pkg"], i["new"], i["cur"]))
        break
PYEOF
)
[ -n "$SEL" ] || { echo "计划里没有这个批次：$VENV/$BATCH" >&2; exit 2; }
POLICY=$(printf '%s\n' "$SEL" | head -1)
# #1130 stopgap，2027-02-01 前复核，负责人 work；--force 仅限人工、自动调用禁用
if [ "$POLICY" != "auto" ] && [ "$FORCE" != "1" ]; then
  echo "该批次需人工批准：确认后加 --force，并在半价窗执行" >&2
  exit 5
fi
if [ "$POLICY" = "auto" ] && [ "$FORCE" != "1" ] \
   && { [ "$VENV" = "asr" ] || [ "$VENV" = "embed" ]; }; then
  mkdir -p "$OUT" 2>/dev/null || true
  MODE=run
  if [ "$DRY" = "1" ]; then MODE=dry; fi
  if ! printf '%s\tvenv=%s\tbatch=%s\tmode=%s\treason=1130\n' "$(date '+%F %T %z')" "$VENV" "$BATCH" "$MODE" >> "$OUT/blocked-1130.log"; then
    echo "WARN: blocked-1130.log 写入失败" >&2
  fi
  if [ "$DRY" = "1" ]; then
    echo "【#1130 止血】$VENV/$BATCH 自动升级已停用（dry-run 亦拦截，退出 6）；人工评估后执行：bash tools/pkg-upgrade-apply.sh --venv $VENV --batch $BATCH --force" >&2
    exit 6
  fi
  echo "【#1130 止血】$VENV/$BATCH 自动升级已停用（退出 6），请人工评估后执行：" >&2
  echo "  bash tools/pkg-upgrade-apply.sh --venv $VENV --batch $BATCH --force" >&2
  echo "  现有快照/备份与 --rollback 保留；复核期至 2027-02-01。" >&2
  exit 6
fi
# #1130 止血：asr/embed 的 --force 仅限人工放行，但留审计
if [ "$FORCE" = "1" ] \
   && { [ "$VENV" = "asr" ] || [ "$VENV" = "embed" ]; }; then
  mkdir -p "$OUT" 2>/dev/null || true
  if ! printf '%s\tvenv=%s\tbatch=%s\tmode=force\treason=1130\n' "$(date '+%F %T %z')" "$VENV" "$BATCH" >> "$OUT/blocked-1130.log"; then
    echo "WARN: blocked-1130.log 写入失败" >&2
  fi
fi
ITEMS=$(printf '%s\n' "$SEL" | tail -n +2)
SPECS=""
say "批次 $VENV/$BATCH（策略 $POLICY）"
while IFS='|' read -r spec old; do
  [ -n "$spec" ] || continue
  echo "    $spec   (当前 $old)"
  SPECS="$SPECS $spec"
done <<< "$ITEMS"
if [ "$DRY" = "1" ]; then say "dry-run：不安装，退出"; exit 0; fi

TS=$(date +%Y%m%d-%H%M%S)
D=$ROLL/$TS/$VENV
mkdir -p "$D"
PIP=$VD/bin/pip
chk_restore_path() { case "$VD" in "$W"/tools/asr-venv|"$W"/tools/embed-venv) return 0;; *) return 1;; esac; }

say "1/4 回滚点：freeze + 硬链接快照"
"$PIP" freeze > "$D/freeze-before.txt" 2>/dev/null || true
if cp -al "$VD" "$D/venv.hl" 2>"$D/snap.err"; then
  say "    快照 ok  $D/venv.hl  ($(du -sh "$D/venv.hl" 2>/dev/null | cut -f1))"
else
  say "    硬链接快照失败（$(head -1 "$D/snap.err" 2>/dev/null)），只能按 freeze 回滚"
fi
say "2/4 安装 --no-deps"
# shellcheck disable=SC2086
if ! env PIP_CONFIG_FILE=/dev/null "$PIP" install --no-deps -i "$MIRROR" --trusted-host "$TRUST" --disable-pip-version-check $SPECS >> "$D/install.log" 2>&1; then
  say "    安装失败，见 $D/install.log"
  restore "$D" "$VD" "$PIP" && say "    已回滚"
  record "$VENV" "$BATCH" "install_failed" "$D" "see install.log"
  exit 3
fi

"$PIP" freeze > "$D/freeze-after.txt" 2>/dev/null || true
EXTRA=$(python3 - "$D/freeze-before.txt" "$D/freeze-after.txt" "$ITEMS" <<'PYEOF'
import sys
before=dict(l.strip().split("==",1) for l in open(sys.argv[1]) if "==" in l)
after=dict(l.strip().split("==",1) for l in open(sys.argv[2]) if "==" in l)
allow={}
for line in sys.argv[3].splitlines():
    if "|" in line:
        spec,old=line.split("|",1); n,v=spec.split("==",1); allow[n.lower()]=v
extra=[]
for k,v in after.items():
    if before.get(k)!=v and k.lower() not in allow: extra.append("%s %s->%s"%(k,before.get(k,"-"),v))
for k in before:
    if k not in after: extra.append("%s removed"%k)
print("|".join(extra))
PYEOF
)
if [ -n "$EXTRA" ]; then
  say "    计划外变化：$EXTRA"
  restore "$D" "$VD" "$PIP" && say "    已回滚"
  record "$VENV" "$BATCH" "unexpected_diff" "$D" "$EXTRA"
  exit 3
fi
say "3/4 差异符合预期"

if bash "$W/tools/pkg-smoke.sh" "$VENV" > "$D/smoke.log" 2>&1; then
  say "    冒烟通过（$(grep -c '^SMOKE_OK' "$D/smoke.log") 项）"
else
  say "    冒烟失败，回滚。日志 $D/smoke.log"
  if restore "$D" "$VD" "$PIP"; then
    bash "$W/tools/pkg-smoke.sh" "$VENV" > "$D/smoke-after-rollback.log" 2>&1 \
      || say "    警告：回滚后冒烟仍失败，需人工"
    record "$VENV" "$BATCH" "rolled_back" "$D" "smoke failed"
    exit 3
  fi
  record "$VENV" "$BATCH" "rollback_failed" "$D" "manual needed"
  exit 4
fi

say "4/4 收口"
record "$VENV" "$BATCH" "ok" "$D" "$(printf '%s' "$SPECS" | tr ' ' ',')"
exit 0
