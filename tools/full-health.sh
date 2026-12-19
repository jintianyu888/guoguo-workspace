#!/usr/bin/env bash
# full-health.sh — 全面体检 v1（2026-12-04 主公令：升级后/重启后必须全面体检，并纳入规则 R48）
# 用法：bash tools/full-health.sh [--fast|--deep]   默认 deep
# 输出：state/reports/full-health-<ts>.md + .json；rc=0 无 FAIL，rc=1 有 FAIL
set -u
export PATH="/home/j/.npm-global/bin:/home/j/.openclaw/tmp/agent-cli:$PATH"
W=/home/j/.openclaw/workspace
cd "$W" || exit 2
MODE=${1:-deep}
TS=$(date +%Y%m%d-%H%M%S)
OUT="$W/state/reports/full-health-$TS.md"
JSON="$W/state/reports/full-health-$TS.json"
ALLOW="$W/state/work/full-health-allow.txt"
mkdir -p "$W/state/reports"
P=0; Wn=0; F=0; BODY=""
ok(){ P=$((P+1)); BODY="$BODY- OK   $1\n"; }
warn(){ Wn=$((Wn+1)); BODY="$BODY- WARN $1\n"; }
bad(){ F=$((F+1)); BODY="$BODY- FAIL $1\n"; }
allowed(){ [ -f "$ALLOW" ] && grep -qxF "$1" "$ALLOW"; }

OC=$(command -v openclaw 2>/dev/null || true)
[ -n "$OC" ] || OC=/home/j/.npm-global/bin/openclaw
VER=$(timeout 20 "$OC" --version 2>/dev/null | tail -1)
if [ -n "$VER" ]; then ok "版本 $VER"; else bad "取不到版本"; fi

H=$(curl -s -o /dev/null -m 10 -w '%{http_code}' http://127.0.0.1:18789/health 2>/dev/null)
if [ "$H" = "200" ]; then ok "网关 health 200"; else bad "网关 health=$H"; fi

PN=$(curl -s -o /dev/null -m 10 -w '%{http_code}' http://127.0.0.1:8899/ 2>/dev/null)
if [ "$PN" = "200" ]; then ok "面板 200"; else bad "面板 http=$PN"; fi

if systemctl --user is-active --quiet openclaw-gateway; then ok "网关单元 active"; else bad "网关单元未 active"; fi

FAILED=$(systemctl --user list-units --state=failed --no-legend 2>/dev/null | awk '{print $1}' | tr -d '●' | grep -v '^$')
if [ -z "$FAILED" ]; then ok "无失败单元"; else
  for u in $FAILED; do
    if allowed "$u"; then warn "失败单元（已豁免）$u"; else bad "失败单元 $u"; fi
  done
fi

CRON=$(timeout 40 "$OC" cron list 2>/dev/null)
if [ -n "$CRON" ]; then
  N=$(printf '%s\n' "$CRON" | grep -cE '^[0-9a-f]{8}-')
  E=$(printf '%s\n' "$CRON" | grep -c 'error')
  if [ "$E" -le 8 ]; then ok "定时任务 $N 条，error 状态 $E 条"; else bad "定时任务 $N 条，error 状态 $E 条（>8）"; fi
else warn "取不到 cron 列表"; fi

MC=$(timeout 60 python3 tools/modelchain-check.py 2>&1 | tail -1)
case "$MC" in *OK*) ok "模型链 $MC";; *) bad "模型链异常：$(printf '%s' "$MC" | cut -c1-100)";; esac

for m in /mnt/x /mnt/d /mnt/e /mnt/h /mnt/nas; do
  if [ ! -d "$m" ]; then warn "盘位未挂载 $m"; continue; fi
  PCT=$(df -P "$m" 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5}')
  FREE=$(df -Ph "$m" 2>/dev/null | awk 'NR==2{print $4}')
  if [ -z "$PCT" ]; then warn "$m 取不到空间"
  elif [ "$PCT" -ge 97 ]; then bad "$m 使用率 ${PCT}%（剩 $FREE）"
  elif [ "$PCT" -ge 90 ]; then warn "$m 使用率 ${PCT}%（剩 $FREE）"
  else ok "$m 使用率 ${PCT}%（剩 $FREE）"; fi
done

TU=$(cat "$W/state/guoguo-tunnel.url" 2>/dev/null | tr -d '\n')
if [ -n "$TU" ]; then
  TC=$(curl -s -o /dev/null -m 8 -w '%{http_code}' -H "Host: ${TU#https://}" http://127.0.0.1:8899/ 2>/dev/null)
  case "$TC" in 200|401) ok "外网隧道 $TU（本地校验 $TC）";; *) warn "外网隧道 $TU 本地校验 $TC";; esac
else warn "无外网隧道地址"; fi

if [ "$MODE" = "deep" ]; then
  DG=$(timeout 240 bash tools/db-integrity-gate.sh 2>&1 | tail -1)
  case "$DG" in *GATE_PASS*) ok "数据库完整性 $DG";; *) bad "数据库完整性 $DG";; esac
  RC=$(timeout 150 python3 tools/rules-check.py 2>&1 | grep -c '❌')
  if [ "$RC" -le 10 ]; then warn "规矩红 $RC 条（存量，见 rules-check）"; else bad "规矩红 $RC 条（>10）"; fi
fi

for t in oc-deadman.timer oc-db-integrity.timer oc-backup-policy.timer oc-model-sentinel.timer oc-guoguo-tunnel-url.timer; do
  if systemctl --user is-enabled --quiet "$t" 2>/dev/null; then ok "定时器 $t 已启用"; else warn "定时器 $t 未启用"; fi
done

TOTAL=$((P+Wn+F))
{
  echo "# 全面体检 $TS（mode=$MODE）"
  echo
  echo "$VER"
  echo
  printf '%b' "$BODY"
  echo
  echo "汇总：PASS $P / WARN $Wn / FAIL $F（共 $TOTAL 项）"
  echo
  if [ "$F" -eq 0 ]; then echo "**结论：合格（FAIL 0）**"; else echo "**结论：不合格（FAIL $F）**"; fi
} > "$OUT"
printf '{"ts":"%s","version":"%s","mode":"%s","pass":%d,"warn":%d,"fail":%d,"report":"%s"}\n' "$TS" "$VER" "$MODE" "$P" "$Wn" "$F" "$OUT" > "$JSON"
tail -4 "$OUT"
if [ "$F" -eq 0 ]; then exit 0; else exit 1; fi
