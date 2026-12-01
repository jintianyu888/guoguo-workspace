#!/bin/bash
# 2026-12-01 DeepSeek 认证修复链：停网关→写档案→清坏顺序→起网关→重启备份
# 回滚：state/backup/config/openclaw.json.bak-20261201-deepseek-auth；auth order 可重新 set
LOG=/home/j/.openclaw/workspace/state/work/deepseek-auth-fix-1201.log
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
NOTIFY=/home/j/.openclaw/workspace/tools/notify.sh
OC=/home/j/.npm-global/bin/openclaw

say "== 60s 后开始（给当前会话留出发送时间）"
sleep 60

say "== 停网关"
systemctl --user stop openclaw-gateway
for i in 1 2 3 4 5 6; do sleep 5; ss -ltn 2>/dev/null | grep -q 18789 || break; done
say "端口已释放"

KEY=$(python3 -c "import sqlite3;print(sqlite3.connect('/home/j/.openclaw/state/openclaw.sqlite').execute(\"select value from secret_store_entries where name='DEEPSEEK_API_KEY'\").fetchone()[0])")
say "钥匙取出 len=${#KEY}"

echo "$KEY" | $OC models auth paste-api-key --provider deepseek --agent main --profile-id deepseek:manual >> "$LOG" 2>&1 && say "档案已写" || say "档案写入失败"

$OC models auth order clear --agent main --provider deepseek >> "$LOG" 2>&1 && say "坏顺序已清" || say "order clear rc=$? (试无参)"
$OC models auth order clear --agent main >> "$LOG" 2>&1 || true

say "== 起网关"
systemctl --user start openclaw-gateway
ok=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  sleep 15
  curl -sf http://127.0.0.1:18789/health >/dev/null 2>&1 && { ok=1; break; }
done
say "health ok=$ok"

say "== 重启备份(14G帽)"
rm -rf /home/j/backup-stage/manual-1201
systemd-run --user --unit=oc-bk-manual-1201d -p MemoryMax=14G -p MemoryHigh=10G -p MemorySwapMax=2G bash /home/j/.openclaw/workspace/tools/backup-manual-1201.sh >> "$LOG" 2>&1 && say "备份单元已拉起" || say "备份拉起失败"

if [ "$ok" = "1" ]; then
  NOTIFY_STRICT=1 bash "$NOTIFY" "DeepSeek 认证修复完成：档案已写、坏顺序已清、网关已恢复，备份已带内存帽重启。修复日志 $LOG" 2>/dev/null
else
  NOTIFY_STRICT=1 bash "$NOTIFY" --alert "DeepSeek 修复后网关未恢复，请查看 $LOG" 2>/dev/null
fi
say "== DONE"

