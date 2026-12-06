#!/bin/bash
# upgrade-sunday-override.sh —— 主公 2026-12-06 07:50「批准今天升级」专项执行器
# 背景：restart-window.sh 按规则周末只重启不升级；主公明确要求今天破例，
#       故在 08:00 受控重启完成后，由本脚本（网关外 systemd 单元）手动跑升级链。
# 安全：备份完整性 rc 必须为 0；网关 HTTP 必须 200；08:00 重启单元必须已结束；
#       upgrade-panel.sh 自带预检 + 四库快照 + 失败自动回滚。
set -uo pipefail
export PATH=/home/j/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
TGT="${1:-2026.12.3}"
LOG=$W/state/work/upgrade-sunday-override.log
say(){ echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
notify(){ timeout 60 bash "$W/tools/notify.sh" "$1" >/dev/null 2>&1 || true; }

say "===== 开始：目标 $TGT ====="

for i in $(seq 1 30); do
  systemctl --user is-active --quiet oc-restart-daily.service || break
  sleep 30
done
say "重启单元已结束（或不存在）"

ok=0
for i in $(seq 1 20); do
  code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:18789/ 2>/dev/null || echo 000)
  [ "$code" = "200" ] && { ok=1; break; }
  sleep 30
done
[ "$ok" = "1" ] || { say "网关未恢复（最后 code=$code），放弃升级"; notify "【升级中止】08:00 重启后网关未恢复 200，今天不升级，保留现场。"; exit 3; }
say "网关 HTTP 200"

if ! timeout 300 bash "$W/tools/backup-integrity.sh" >>"$LOG" 2>&1; then
  say "备份完整性未通过，放弃升级"; notify "【升级中止】备份完整性未通过，今天不升级。"; exit 4
fi
say "备份完整性通过"

if timeout 600 bash "$W/tools/full-health.sh" deep >>"$LOG" 2>&1; then
  say "体检通过"
else
  rc=$?
  say "体检未通过 rc=$rc，放弃升级"; notify "【升级中止】重启后体检未通过，今天不升级。"; exit 5
fi

say "开始 upgrade-panel.sh --target $TGT"
if timeout 2400 bash "$W/tools/upgrade-panel.sh" --target "$TGT" >>"$LOG" 2>&1; then
  say "升级完成：$(openclaw --version 2>/dev/null | tail -1)"
  notify "【升级完成】OpenClaw 已升到 $TGT 并通过体检，详见 state/work/upgrade-panel.log"
else
  rc=$?
  say "升级失败 rc=$rc（upgrade-panel 已尝试回滚）"
  notify "【升级失败】rc=$rc，已尝试自动回滚，请查看 state/work/upgrade-panel.log"
  exit 6
fi
say "===== 结束 ====="
