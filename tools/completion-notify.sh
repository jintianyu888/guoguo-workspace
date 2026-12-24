#!/usr/bin/env bash
# completion-notify.sh —— 每完成一项立刻报「已完成什么 + 下一步做什么」
# 用法: completion-notify.sh --no 123 --did "做了什么(证据)" --next "下一步" [--by main] [--quiet]
set -uo pipefail
W=/home/j/.openclaw/workspace
NO=""; DID=""; NEXT=""; BY="main"; QUIET=0; EVID=""; FORCE_OWNER=0
while [ $# -gt 0 ]; do
  case "$1" in
    --no) NO=$2; shift 2;;
    --did) DID=$2; shift 2;;
    --evidence) EVID=$2; shift 2;;
    --next) NEXT=$2; shift 2;;
    --by) BY=$2; shift 2;;
    --quiet) QUIET=1; shift;;
    --to-owner) FORCE_OWNER=1; shift;;
    *) shift;;
  esac
done
TITLE=$(python3 - <<EOF
import sqlite3
c=sqlite3.connect("$W/state/tasks/tasks.db")
r=c.execute("select title from tasks where no=?",("${NO:-0}",)).fetchone()
print((r[0] if r else "")[:60])
EOF
)
# 2026-12-24 修：no=0 是 12-07 已关闭的旧任务（升级 B 机 OpenClaw），拿它播报会张冠李戴（backup 18:35-18:40 连发 3 条触发刷屏静音）
if [ -z "${NO:-}" ] || [ "${NO:-0}" = "0" ]; then TITLE="（未关联任务号）"; fi
[ -z "$NEXT" ] && NEXT="继续推进在办任务（见 20:30 晚间简报）"
WHO=$(python3 - <<EOF
import sqlite3
c=sqlite3.connect("$W/state/tasks/tasks.db")
r=c.execute("select coalesce(who,'') from tasks where no=?",("${NO:-0}",)).fetchone()
print(r[0] if r else "")
EOF
)
OWNER_FLAG=""
if [ "$FORCE_OWNER" = "1" ] || [ "$WHO" = "主公" ] || [ "$BY" = "owner" ]; then OWNER_FLAG="--to-owner"; fi
MSG="✅ 完成｜${TITLE} #${NO}
· 完成步骤：${DID:-已完成}
· 证据：${EVID:-见工作日志/验收记录}
· 下一步：${NEXT}
· 执行人：${BY}"
[ "$QUIET" = "1" ] && { echo "$MSG"; exit 0; }
bash "$W/tools/notify.sh" $OWNER_FLAG "$MSG" >/dev/null 2>&1 || bash "$W/tools/notify.sh" $OWNER_FLAG "$MSG"
echo "$MSG"
mkdir -p "$W/state/log" 2>/dev/null; printf '%s\n' "$(date +%FT%T) no=$NO by=$BY | $(echo "$MSG" | tr '\n' ' ')" >> "$W/state/log/completion.log"
