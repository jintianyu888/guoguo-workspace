#!/bin/bash
# auth-repair-1203.sh —— 用户批准：停网关跑 doctor --fix 补推理账号记录，再起网关并验证
set -u
export PATH=/home/j/.local/bin:/home/j/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
LOG=$W/state/work/auth-repair-1203.log
CLI=/home/j/.openclaw/tmp/agent-cli/openclaw
NOTIFY="bash $W/tools/notify.sh"
say(){ echo "[$(date "+%F %T")] $*" | tee -a "$LOG"; }
say "== 等待 90s 让主公收到通知"
sleep 90
say "== 停网关"
systemctl --user stop openclaw-gateway
for i in $(seq 1 30); do ss -ltn 2>/dev/null | grep -q ":18789" || break; sleep 2; done
say "端口已释放"
say "== doctor --fix"
timeout 300 $CLI doctor --fix >>"$LOG" 2>&1; say "doctor rc=$?"
say "== 检查 auth 概况"
timeout 60 $CLI models auth list 2>&1 | head -20 >>"$LOG"
say "== 起网关"
systemctl --user start openclaw-gateway
ok=0
for i in $(seq 1 24); do
  c=$(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18789/health 2>/dev/null)
  [ "$c" = "200" ] && { ok=1; break; }
  sleep 5
done
say "health_ok=$ok"
if [ "$ok" != "1" ]; then
  $NOTIFY "【账号修复】网关重启后健康检查失败，需人工介入。日志 state/work/auth-repair-1203.log" || true
  exit 2
fi
say "== 触发一次任务验证"
ID=$($CLI cron list --all --json 2>/dev/null | python3 -c "import json,sys;d=json.load(sys.stdin);j=d.get('jobs',d);print(next((x['id'] for x in j if '今日计划表' in x.get('name','')), ''))")
say "目标任务 id=$ID"
[ -n "$ID" ] && $CLI cron run "$ID" >/dev/null 2>&1 && say "已入队"
sleep 60
ST=$($CLI cron list --all --json 2>/dev/null | python3 -c "import json,sys;d=json.load(sys.stdin);j=d.get('jobs',d);print(next((str(x.get('lastRunStatus')) for x in j if '今日计划表' in x.get('name','')),'?'))")
say "验证任务状态=$ST"
if [ "$ST" = "ok" ] || [ "$ST" = "success" ]; then
  $NOTIFY "【账号修复】完成：doctor --fix 已跑，网关健康 200，任务恢复运行（$ST）" || true
else
  $NOTIFY "【账号修复】doctor 已跑、网关 200，但测试任务仍为 $ST，需再看日志" || true
fi
say "== DONE"
