#!/bin/bash
# 2026-12-01 认证顺序修复：main/law 两个 agent 的 deepseek order 指向不存在的档案，清掉改走 inline key
# 回滚：order 可重设（openclaw models auth order set 或直接改回 state_json）
LOG=/home/j/.openclaw/workspace/state/work/auth-order-fix-1201.log
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
say "== 60s 后开始"
sleep 60
say "== 停网关"
systemctl --user stop openclaw-gateway
for i in 1 2 3 4 5 6; do sleep 5; ss -ltn 2>/dev/null | grep -q 18789 || break; done

python3 - <<'PYEOF' >> "$LOG" 2>&1
import sqlite3, json
for agent in ('main','law'):
    p=f'/home/j/.openclaw/agents/{agent}/agent/openclaw-agent.sqlite'
    db=sqlite3.connect(p)
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    row=db.execute("select state_json from auth_profile_state limit 1").fetchone()
    if row:
        j=json.loads(row[0])
        j.get('order',{}).pop('deepseek',None)
        j.get('lastGood',{}).pop('deepseek',None)
        db.execute("update auth_profile_state set state_json=? where state_key='primary'",(json.dumps(j,ensure_ascii=False),))
        db.commit()
        print(agent, 'order已清, quick_check=', db.execute('PRAGMA quick_check').fetchone()[0])
    db.close()
PYEOF

say "== 起网关"
systemctl --user start openclaw-gateway
ok=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  sleep 15
  curl -sf http://127.0.0.1:18789/health >/dev/null 2>&1 && { ok=1; break; }
done
say "health ok=$ok"

say "== 等 deepseek 真实请求(3分钟)"
ds200=0
for i in 1 2 3 4 5 6; do
  sleep 30
  n=$(journalctl --user -u openclaw-gateway --since "-3 min" --no-pager 2>/dev/null | grep -iE 'provider=deepseek' | grep -c 'status=200')
  [ "$n" -gt 0 ] && { ds200=$n; break; }
done
say "deepseek_200=$ds200"

if [ "$ok" = "1" ] && [ "$ds200" -gt 0 ]; then
  NOTIFY_STRICT=1 bash /home/j/.openclaw/workspace/tools/notify.sh "✅ DeepSeek 修复验证通过：main/law 坏认证顺序已清，网关恢复，实测 200 响应 $ds200 条。日志 $LOG" 2>/dev/null
else
  NOTIFY_STRICT=1 bash /home/j/.openclaw/workspace/tools/notify.sh --alert "⚠ DeepSeek 修复后验证未过（health=$ok, 200数=$ds200），日志 $LOG" 2>/dev/null
fi
say "== DONE"

