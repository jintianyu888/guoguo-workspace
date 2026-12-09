#!/bin/bash
# cred-migrate-offline.sh —— #1092 明文密钥迁移（离线阶段）
# 背景：2026-12-05 已把 10 个 provider 的 apiKey 从 openclaw.json 明文迁到 secrets store（SecretRef）。
#       但 12-01 排障时用 paste-api-key 建的 4 个 auth profile 仍以明文存在 state/openclaw.sqlite，
#       且会 shadow 掉 config 里的 SecretRef。openclaw models auth 只允许离线改，因此放在停机窗口执行。
# 用法：sudo? 不需要。必须先停网关（由重启窗口负责），本脚本只做校验+迁移+验证。
set -uo pipefail
W=/home/j/.openclaw/workspace
TS=$(date +%Y%m%d-%H%M%S)
BK=/home/j/.openclaw/state/backup/cred-migrate-$TS
LOG=$W/state/work/cred-migrate.log
say(){ echo "$(date '+%F %T') $*" | tee -a "$LOG"; }

# 1. 守卫：网关必须在停
if systemctl --user is-active --quiet openclaw-gateway; then
  say "ABORT: gateway still running; this migration is offline-only"
  exit 2
fi

# 2. 备份
mkdir -p "$BK"
cp -a /home/j/.openclaw/openclaw.json "$BK/" 2>/dev/null
cp -a /home/j/.openclaw/state/openclaw.sqlite "$BK/" 2>/dev/null
say "backup -> $BK"

# 3. 找出明文 profile
BEFORE=$(openclaw secrets audit 2>&1 | head -1)
say "audit before: $BEFORE"

PROFILES=$(openclaw models auth list --json 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    sys.exit(0)
items = d if isinstance(d,list) else d.get("profiles") or []
config=json.load(open("/home/j/.openclaw/openclaw.json",encoding="utf-8"))
refd={k for k,v in (config.get("models",{}).get("providers") or {}).items()
      if isinstance(v.get("apiKey"),dict) and v["apiKey"].get("source")=="store"}
for p in items:
    pid=p.get("id") or p.get("profileId") or ""
    prov=(p.get("provider") or "").split(":")[0]
    if prov in refd:
        print(pid)
' 2>/dev/null)

FAIL=0
if [ -z "$PROFILES" ]; then
  say "no plaintext profile matching store-backed providers; nothing to logout"
else
  for pid in $PROFILES; do
    say "logout $pid"
    # 2026-12-09 修正：logout 用位置参数 + --yes（旧写法 --profile-id 不被识别，导致 12-07 整轮空跑）
    if ! openclaw models auth logout "$pid" --yes >>"$LOG" 2>&1; then
      say "ERROR logout failed: $pid"
      FAIL=1
    fi
  done
fi

# 4. 验证（明文必须归零，否则自动回滚并失败退出，标记保留等下次窗口）
AFTER=$(openclaw secrets audit 2>&1 | head -1)
say "audit after: $AFTER"
if echo "$AFTER" | grep -q 'plaintext=0'; then
  say "PASS plaintext=0"
else
  say "FAIL plaintext remains -> auto restore from $BK"
  cp -a "$BK/openclaw.sqlite" /home/j/.openclaw/state/openclaw.sqlite 2>/dev/null && say "restored openclaw.sqlite from backup"
  FAIL=1
fi
exit $FAIL
