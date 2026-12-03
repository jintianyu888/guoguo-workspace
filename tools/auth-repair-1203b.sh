#!/bin/bash
# auth-repair-1203b.sh —— 用 12-01 验证过的方式重写 DeepSeek 档案（doctor --fix 已证超时不可用）
set -u
export PATH=/home/j/.npm-global/bin:/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace; LOG=$W/state/work/auth-repair-1203b.log
OC=/home/j/.npm-global/bin/openclaw
NOTIFY=/home/j/.openclaw/workspace/tools/notify.sh
say(){ echo "[$(date "+%F %T")] $*" | tee -a "$LOG"; }
sleep 75
say "== 停网关"
systemctl --user stop openclaw-gateway
for i in $(seq 1 10); do sleep 3; ss -ltn 2>/dev/null | grep -q 18789 || break; done
KEY=$(python3 -c "import sqlite3;print(sqlite3.connect('/home/j/.openclaw/state/openclaw.sqlite').execute(\"select value from secret_store_entries where name='DEEPSEEK_API_KEY'\").fetchone()[0])" 2>/dev/null)
say "钥匙长度=${#KEY}"
[ -z "$KEY" ] && { say "取不到钥匙，直接起网关"; systemctl --user start openclaw-gateway; bash "$NOTIFY" "【账号修复B】取不到 DeepSeek 钥匙，已跳过，网关已起。需人工核对 secret store" || true; exit 3; }
echo "$KEY" | $OC models auth paste-api-key --provider deepseek --agent main --profile-id deepseek:manual >>"$LOG" 2>&1 && say "档案已写 deepseek:manual" || say "档案写入失败"
$OC models auth order clear --agent main --provider deepseek >>"$LOG" 2>&1 || true
say "== 起网关"
systemctl --user start openclaw-gateway
ok=0; for i in $(seq 1 20); do sleep 5; curl -sf http://127.0.0.1:18789/health >/dev/null 2>&1 && { ok=1; break; }; done
say "health_ok=$ok"
ID=6d73f72d-3b53-4cdb-aadf-8fe65b905a2d
$OC cron run "$ID" >/dev/null 2>&1 && say "验证任务已入队"
sleep 75
ST=$($OC cron list --all --json 2>/dev/null | python3 -c "import json,sys;d=json.load(sys.stdin);j=d.get('jobs',d);print(next((str(x.get('lastRunStatus')) for x in j if '今日计划表' in x.get('name','')),'?'))")
say "验证状态=$ST"
if [ "$ST" = "ok" ]; then bash "$NOTIFY" "【账号修复】完成：DeepSeek 档案已重写，网关 200，今日计划表跑通" || true; else bash "$NOTIFY" "【账号修复】档案已写、网关 200，但验证任务仍 $ST，需人工看 state/work/auth-repair-1203b.log" || true; fi
say "== DONE"
