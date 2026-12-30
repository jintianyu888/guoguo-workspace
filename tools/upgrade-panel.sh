#!/bin/bash
# upgrade-panel.sh v1 —— 面板「一键升级」背后的完整流程（npm 直装 + 快照 + 回滚）
# 用法：upgrade-panel.sh [--target X] [--dry-run]
# 阶段：预检 → 四库快照 → 停看门狗/网关 → npm 直装 → 安全重启 → 校验 → 失败回滚 → 飞书报告
set -uo pipefail
export PATH=/home/j/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
WS=/home/j/.openclaw/workspace
# 2026-11-30 告警吞错整改（批次2）
NOTIFY_STRICT=1
. "$WS/tools/lib-notify-strict.sh"
STATE=/home/j/.openclaw
RC=0; NTFAIL=0
LOG=$WS/state/work/upgrade-panel.log
FLAG=$WS/state/work/.upgrade-running
PAUSE=$WS/state/work/.watchdog-pause
TS=$(date +%Y%m%d-%H%M%S)
SNAP=$STATE/state/backup/upgrade-snap-$TS
DRY=0
TGT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --target) TGT="$2"; shift 2 ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done
FROM=$(openclaw --version 2>/dev/null | awk '{print $2}')
[ -z "$TGT" ] && TGT=$(timeout 60 npm view openclaw version 2>/dev/null | tail -1)
say(){ echo "[$(date "+%F %T")] $*" | tee -a "$LOG"; }
# 2026-11-30：通知失败不再吞；成功通告类走 lenient（通知失败不改升级结论，但必须留痕）
nt(){ local rc=0; NOTIFY_IMPORTANT=1 NOTIFY_LENIENT=1 notify_strict say "$1" 60 || rc=$?; if [ "$rc" != 0 ]; then NTFAIL=$((NTFAIL+1)); say "  ⚠ 飞书通知失败 rc=$rc（state/work/notify-callsite-fail.jsonl）"; fi; }
fail(){ say "✗ $*"; nt "❌ 升级中止：$*"; exit 1; }

want_watchdog=0
cleanup(){
  rm -f "$FLAG"
  if [ "$want_watchdog" = "1" ]; then
    rm -f "$PAUSE"
    systemctl --user start oc-gateway-watchdog.timer >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

say "===== 升级开始 当前=$FROM 目标=$TGT dryrun=$DRY ====="
[ -z "$TGT" ] && fail "取不到目标版本（npm view 失败）"

# ---------- 1) 预检 ----------
[ -f "$FLAG" ] && fail "已有升级在进行（.upgrade-running）"
[ -f "$WS/state/work/.safe-restart-running" ] && fail "有安全重启在进行"
ps -eo args= | grep -E "openclaw update( |$)|npm (i|install) -g openclaw|upgrade-openclaw\.sh|upgrade-npm-direct\.sh" | grep -vE "grep|update status|upgrade-panel" | grep -q . && fail "检测到并行的升级进程"
pgrep -af "openclaw backup create" >/dev/null && fail "备份正在进行，等它结束再升级"
AVAIL=$(df -Pk / | awk 'NR==2{print int($4/1024/1024)}')
[ "$AVAIL" -lt 20 ] && fail "根分区可用仅 ${AVAIL}G（需 ≥20G）"
say "预检：磁盘可用 ${AVAIL}G"
if ! bash "$WS/tools/upgrade-preflight.sh" >>"$LOG" 2>&1; then
  fail "升级预检脚本失败（见 $LOG）"
fi
say "预检：upgrade-preflight.sh 通过"
if ! timeout 120 npm view "openclaw@$TGT" version >/dev/null 2>&1; then
  fail "目标版本 $TGT 在 npm 上不存在"
fi
say "预检：目标版本存在"
# 2026-12-07 历史坑：SQLite 维护进程持锁会让 Doctor 收尾失败（网关仍能起，不阻塞升级）
if pgrep -f 'sqlite-maintenance' >/dev/null 2>&1; then
  say "⚠ 预检：SQLite 维护进程在跑，Doctor 可能锁冲突（历史坑，不阻塞升级）"
fi
if [ "$DRY" = "1" ]; then
  say "演练模式：预检全部通过，不安装"
  nt "🧪 升级演练通过：$FROM → $TGT（未安装）"
  exit 0
fi

# ---------- 1.5) 复用优先闸门（2026-11-21 主公令：先查经验再动手）----------
bash "$WS/tools/exp-gate.sh" 升级 2>&1 | tee -a "$LOG" | sed -n '1,10p'

# ---------- 2) 四库快照 ----------
mkdir -p "$SNAP"
say "快照数据库 → $SNAP"
OUT=$(python3 - "$SNAP" <<'PY'
import sqlite3, os, sys
snap=sys.argv[1]
dbs=[("/home/j/.openclaw/state/openclaw.sqlite","openclaw.sqlite"),
     ("/home/j/.openclaw/lcm.db","lcm.db"),
     ("/home/j/.openclaw/state/ledger.db","ledger.db"),
     ("/home/j/.openclaw/agents/main/agent/openclaw-agent.sqlite","openclaw-agent.sqlite")]
ok=0
for src,name in dbs:
    if not os.path.exists(src) or os.path.getsize(src)<4096:
        print("skip",name); continue
    dst=os.path.join(snap,name)
    s=sqlite3.connect(f"file:{src}?mode=ro",uri=True); d=sqlite3.connect(dst)
    s.backup(d); d.close()
    q=sqlite3.connect(dst).execute("pragma quick_check").fetchone()[0]
    if q!="ok": print("BAD",name,q); sys.exit(3)
    print("ok",name,os.path.getsize(dst)); ok+=1
print("snap_ok",ok)
PY
)
echo "$OUT" | tee -a "$LOG"
echo "$OUT" | grep -q "^snap_ok" || fail "数据库快照失败"
[ "$(echo "$OUT" | grep -c '^ok')" -ge 3 ] || fail "有效快照少于 3 个"
# 11.6 迁移要求的 custody 在 client/credentials.sqlite，一并备（非 sqlite 备份 API，用文件拷贝）
if [ -f /home/j/.openclaw/client/credentials.sqlite ]; then
  cp -f /home/j/.openclaw/client/credentials.sqlite "$SNAP/credentials.sqlite" && say "  已备份 credentials.sqlite"
fi
cp -f /home/j/.openclaw/state/agents-registry.json "$SNAP/agents-registry.json" 2>/dev/null && say "  已备份 agents-registry.json"

# ---------- 3) 停看门狗 + 网关 ----------
touch "$FLAG"
touch "$PAUSE"
systemctl --user stop oc-gateway-watchdog.timer >/dev/null 2>&1
systemctl --user stop oc-gateway-watchdog.service >/dev/null 2>&1
want_watchdog=1
say "已暂停看门狗，停止网关"
systemctl --user stop openclaw-gateway.service >/dev/null 2>&1
for i in $(seq 1 30); do pgrep -af "openclaw-gateway" >/dev/null || break; sleep 2; done
pgrep -af "openclaw-gateway" >/dev/null && { systemctl --user start openclaw-gateway >/dev/null 2>&1; fail "网关未能在 60s 内停止"; }
# 2026-11-30：stop 之后补 is-active 复验（pgrep 只看进程，不管 systemd 重启竞争）
if systemctl --user is-active --quiet openclaw-gateway.service; then
  systemctl --user stop openclaw-gateway.service >/dev/null 2>&1 || true
  sleep 3
  if systemctl --user is-active --quiet openclaw-gateway.service; then
    systemctl --user start openclaw-gateway >/dev/null 2>&1 || true
    fail "网关服务仍为 active（stop 未生效），拒绝继续升级"
  fi
fi

# ---------- 4) 安装 ----------
say "npm i -g openclaw@$TGT ..."
if ! npm i -g "openclaw@$TGT" >>"$LOG" 2>&1; then
  ROLLBACK_REASON="npm 安装失败"; ROLLBACK=1
fi
NEW=$(openclaw --version 2>/dev/null | awk '{print $2}')
say "安装后版本：$NEW"
[ "${ROLLBACK:-0}" = "0" ] && [ "$NEW" != "$TGT" ] && { ROLLBACK=1; ROLLBACK_REASON="版本未变为 $TGT（实际 $NEW）"; }

# ---------- 4.5) 配置兼容 + state 库迁移（2026-11-21 新增）----------
# 11.6 起 schema 已删除 agents.defaults.heartbeat；不摘掉会"装机成功但 agent/cron 加载为 0"
if [ "${ROLLBACK:-0}" = "0" ]; then
  say "配置兼容：摘除 agents.defaults.heartbeat（11.6 已无此键）"
  python3 - /home/j/.openclaw/openclaw.json >>"$LOG" 2>&1 <<'PY' || say "  摘除脚本 rc=$?（不阻断）"
import json, sys
p = sys.argv[1]
d = json.load(open(p))
hb = d.get("agents", {}).get("defaults", {}).pop("heartbeat", None)
json.dump(d, open(p, "w"), ensure_ascii=False, indent=2)
print("removed heartbeat:", bool(hb))
PY
  say "doctor --fix（迁移 state 库 schema，需网关已停；此时网关已在第 3 步停止）"
  # 2026-12-25 修（12-25 08:00 升 12.20 失败根因）：停网关后清掉陈旧 plugin-lifecycle 租约
  # 不清的话 doctor 会等旧网关的租约 TTL（~4min），到期交接时报 SQLITE_IOERR_SHORT_READ(522) 中止 → 迁移未完 → 新版本 cron=0 → 回滚
  python3 - "$SNAP" >>"$LOG" 2>&1 <<'PY' || say "  租约清理 rc=$?（不阻断）"
import sqlite3, json, os, sys
db = '/home/j/.openclaw/state/openclaw.sqlite'
c = sqlite3.connect(db, timeout=15)
cond = "scope like '%plugin-lifecycle%' or lease_key like '%plugin-lifecycle%' or owner like 'plugins.lifecycle.lease:%'"
rows = c.execute("select scope,lease_key,owner,expires_at from state_leases where " + cond).fetchall()
if rows:
    open(os.path.join(sys.argv[1], 'stale-leases.json'), 'w').write(json.dumps(rows, ensure_ascii=False))
    c.execute("delete from state_leases where " + cond)
    c.commit()
    print("cleared stale plugin-lifecycle leases:", len(rows))
else:
    print("no stale plugin-lifecycle lease")
PY
  # 2026-12-27：12.21 的 legacy state migration 在 19G state 上 >15min，900s 被 SIGTERM 打断 -> 放宽到 1200s
  # （外层 restart-window.sh timeout 2400s / unit TimeoutStartSec 2700s，1200s 留足余量）
  timeout 1200 openclaw doctor --fix >>"$LOG" 2>&1
  DRC=$?
  say "  doctor rc=$DRC"
  # 2026-11-26 事故 S0051：迁移后立刻验库，坏了直接回滚（回滚会还原四库快照）
  if ! timeout 180 bash "$WS/tools/db-integrity-gate.sh" >/tmp/dbgate-panel.out 2>&1; then
    say "  ✗ 迁移后库完整性损坏：$(grep ^BAD /tmp/dbgate-panel.out | head -2 | tr "\n" " ")"
    ROLLBACK=1; ROLLBACK_REASON="迁移后 state 库完整性损坏"
  fi
  [ "$DRC" != "0" ] && say "  ⚠ doctor 非零（不直接判失败，交由第 5 步健康校验与第 6 步版本/清单核对判定）"
fi

# ---------- 5) 重启 + 校验 ----------
if [ "${ROLLBACK:-0}" = "0" ]; then
  say "启动网关（升级自持：网关已在第 3 步停止，此处直接拉起并按 health 校验）"
  systemctl --user start openclaw-gateway.service >>"$LOG" 2>&1
  RRC=$?
  H=000
  for i in $(seq 1 60); do
    H=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:18789/health || echo 000)
    [ "$H" = "200" ] && break
    sleep 3
  done
  say "restart_rc=$RRC health=$H"
  [ "$RRC" != "0" ] && { ROLLBACK=1; ROLLBACK_REASON="restart-gateway rc=$RRC"; }
  [ "$H" != "200" ] && { ROLLBACK=1; ROLLBACK_REASON="升级后 health=$H"; }
  # 2026-11-21 新增：清单加载校验（11.6 曾出现配置校验失败导致 agents/cron 全为 0 的"空壳"）
  if [ "${ROLLBACK:-0}" = "0" ]; then
    # 2026-12-27 修（12-25、12-27 两次升级因 cron 清单=0 误回滚）：
    # 刚起网关时 cron.list 首次可达 30s+，CLI 单发会空返回 -> 当成 0 -> 误判回滚。
    # 改为最多 3 次重试（每次等 15s），并用退出码区分「真 0」与「CLI 失败」。
    ACNT=""; CCNT=""
    for i in 1 2 3; do
      AOUT=$(timeout 120 openclaw agents list --json 2>/dev/null); ARC=$?
      COUT=$(timeout 150 python3 /home/j/.openclaw/workspace/tools/cron-list-effective.py 2>/dev/null); CRC=$?
      ACNT=$(printf '%s' "$AOUT" | python3 -c "import json,sys;d=json.load(sys.stdin);print(len(d if isinstance(d,list) else d.get('agents',[])))" 2>/dev/null)
      CCNT=$(printf '%s' "$COUT" | python3 -c "import json,sys;d=json.load(sys.stdin);j=d if isinstance(d,list) else d.get('jobs',[]);print(len(j))" 2>/dev/null)
      [ "$ARC" = "0" ] && [ "$CRC" = "0" ] && [ -n "$ACNT" ] && [ -n "$CCNT" ] && break
      say "  清单读取失败/空（第 $i 次）：agents_rc=$ARC cron_rc=$CRC agents='$ACNT' cron='$CCNT'，15s 后重试"
      sleep 15
    done
    ACNT=${ACNT:-0}; CCNT=${CCNT:-0}
    case "$ACNT" in ''|*[!0-9]*) ACNT=0;; esac
    case "$CCNT" in ''|*[!0-9]*) CCNT=0;; esac
    say "  清单：agents=$ACNT cron=$CCNT"
    [ "$ACNT" -ge 30 ] || { ROLLBACK=1; ROLLBACK_REASON="agents 清单少（$ACNT < 30）"; }
    [ "$CCNT" -ge 90 ] || { ROLLBACK=1; ROLLBACK_REASON="cron 清单少（$CCNT < 90）"; }
  fi
fi

# ---------- 6) 失败回滚 ----------
if [ "${ROLLBACK:-0}" = "1" ]; then
  say "✗ 触发回滚：$ROLLBACK_REASON"
  nt "⚠️ 升级失败（$ROLLBACK_REASON），正在回滚到 $FROM"
  python3 "$WS/tools/upgrade-failure-log.py" add --status rollback --from "$FROM" --to "$NEW" --stage "验收" --reason "$ROLLBACK_REASON" --log "$LOG" >>"$LOG" 2>&1 || true
  npm i -g "openclaw@$FROM" >>"$LOG" 2>&1
  for f in openclaw.sqlite lcm.db ledger.db openclaw-agent.sqlite; do
    case "$f" in
      openclaw.sqlite) dst=/home/j/.openclaw/state/openclaw.sqlite ;;
      lcm.db) dst=/home/j/.openclaw/lcm.db ;;
      ledger.db) dst=/home/j/.openclaw/state/ledger.db ;;
      openclaw-agent.sqlite) dst=/home/j/.openclaw/agents/main/agent/openclaw-agent.sqlite ;;
    esac
    [ -f "$SNAP/$f" ] && cp -f "$SNAP/$f" "$dst"
  done
  [ -f "$SNAP/credentials.sqlite" ] && cp -f "$SNAP/credentials.sqlite" /home/j/.openclaw/client/credentials.sqlite && say "  已回滚 credentials.sqlite"
  [ -f "$SNAP/agents-registry.json" ] && cp -f "$SNAP/agents-registry.json" /home/j/.openclaw/state/agents-registry.json && say "  已回滚 agents-registry.json"
  # 2026-11-26：旧版二进制会被降级保护挡住（config 版本戳），先改戳
  python3 "$WS/tools/stamp-config-version.py" "$FROM" >>"$LOG" 2>&1
  ALLOW_UPGRADE_RESTART=1 bash "$WS/tools/restart-gateway.sh" --reason "升级失败回滚 $FROM" >>"$LOG" 2>&1
  H2=000
  for i in $(seq 1 40); do
    H2=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:18789/health || echo 000)
    [ "$H2" = "200" ] && break
    sleep 3
  done
  V2=$(openclaw --version 2>/dev/null | awk '{print $2}')
  nt "↩️ 已回滚：版本 $V2（health=$H2）。快照 $SNAP。原因：$ROLLBACK_REASON"
  say "回滚完成 版本=$V2 health=$H2"
  python3 "$WS/tools/upgrade-report.py" --from "$FROM" --to "$NEW" >>"$LOG" 2>&1 || true
  SUM="$WS/state/reports/upgrade-report-$NEW.summary.txt"
  [ -f "$SUM" ] && nt "$(cat "$SUM")"
  exit 1
fi

# ---------- 7) 收尾 ----------
bash "$WS/tools/sqlite-probe-timeout-patch.sh" apply >>"$LOG" 2>&1 || true
SC=$(timeout 120 bash "$WS/tools/stability-check.sh" 2>/dev/null | grep -E "^结果|PASS" | tail -1)
say "稳定自检：${SC:-未取到}"
PUC=$(bash "$WS/tools/post-upgrade-check.sh" 2>&1 | tail -1)
say "兼容自检：${PUC:-未取到}"
# 2026-12-04 主公令：升级完必须产出「这版改了什么 / 对我们有什么影响」简报并推送
CLRPT=$(python3 "$WS/tools/upgrade-changelog.py" 2>&1 | tail -1)
say "变更简报：${CLRPT:-未取到}"
# 2026-11-30：原来 `; echo ok` 把对账失败洗成 ok（假绿），改为真看 rc
# 2026-12-07 主公令：升级后生成完整报告（时间/准备/检查/数据/评分/总账）并推送
python3 "$WS/tools/upgrade-report.py" --from "$FROM" --to "$NEW" >>"$LOG" 2>&1 || true
SUM="$WS/state/reports/upgrade-report-$NEW.summary.txt"
[ -f "$SUM" ] && nt "$(cat "$SUM")"
VRRC=0
bash "$WS/tools/version-reconcile.sh" >/dev/null 2>&1 || VRRC=$?
if [ "$VRRC" = "0" ]; then say "两端版本对账：ok"; else say "两端版本对账失败 rc=$VRRC（见 state/work/version-drift.json）"; RC=1; fi
# 2026-11-21 主公令：每次升级都落运行记录；技能若没跟上当天日期就写待更新提醒
RUNS=/home/j/.openclaw/shared-skills/openclaw-upgrade/references/runs.md
mkdir -p "$(dirname "$RUNS")" 2>/dev/null || true
[ -f "$RUNS" ] || printf '# 升级运行记录（upgrade-panel.sh 自动追加）\n\n| 时间 | 从 | 到 | 结果 | agents | cron | 摘要 |\n|---|---|---|---|---|---|---|\n' > "$RUNS"
printf '| %s | %s | %s | ok | %s | %s | upgrade-panel 自动 |\n' "$(date '+%F %H:%M')" "$FROM" "$NEW" "${ACNT:--}" "${CCNT:--}" >> "$RUNS"
SK=/home/j/.openclaw/shared-skills/openclaw-upgrade/SKILL.md
if ! grep -q "updated: $(date +%F)" "$SK" 2>/dev/null; then
  mkdir -p "$WS/state/skills"
  echo "$(date '+%F %H:%M') 升级 $FROM→$NEW 已完成，openclaw-upgrade 技能未回写当天（须补案例+坑+version+1）" >> "$WS/state/skills/pending-upgrade-skill.txt"
fi
nt "✅ 升级完成：$FROM → $NEW（health=200，快照 $SNAP）${SC:+｜$SC}${CLRPT:+｜$CLRPT}"
# 2026-12-07 主公令：每次升级都写结构化台账，失败原因供下次预检复用
python3 "$WS/tools/upgrade-failure-log.py" add --status ok --from "$FROM" --to "$NEW" --stage "完成" --reason "health=200 agents=$ACNT cron=$CCNT" --log "$LOG" >>"$LOG" 2>&1 || true
# ---------- 8) B 机同步升级（2026-11-07 主公令） ----------
# B 的 shell 通道只对 agent 开放（CLI 调 system.run 会被拒绝），因此由 agent turn 执行。
BVER=""
if [ "${SKIP_B:-0}" = "1" ]; then
  BRES="B机按参数跳过"
else
  if [ "${AUTO_B:-1}" = "1" ]; then
    say "触发 B 机升级（agent 执行，最多 30 分钟）"
    if timeout 1800 openclaw agent --agent main --message-file "$WS/tools/upgrade-b-prompt.md" >>"$LOG" 2>&1; then
      BRES="B机升级已触发（agent 执行，结果另报）"
    else
      # 由 agent 会话内直接跑升级时，嵌套 agent 调用会被 attribution 护栏拦下 → 退回待办
      python3 "$WS/tools/tasks-db.py" add 0 "升级 B 机 OpenClaw 到 $NEW" status=pending kind=task prio=2 \
        verify="exec host=node: cmd /c openclaw --version 输出 $NEW" \
        note="A 已升级完成；agent 触发被拦，需人工/下次会话执行；步骤见 docs/B机升级流程-20261107.md" --force >>"$LOG" 2>&1 || true
      BRES="B机待升级（触发被拦，已入待办）"
    fi
  else
    python3 "$WS/tools/tasks-db.py" add 0 "升级 B 机 OpenClaw 到 $NEW" status=pending kind=task prio=2 \
      verify="exec host=node: cmd /c openclaw --version 输出 $NEW" \
      note="A 机升级完成于 $(date +%F) $(date +%H:%M)；步骤见 docs/B机升级流程-20261107.md" --force >>"$LOG" 2>&1 || true
    BRES="B机待升级（已入待办）"
  fi
fi

say "===== 升级结束 ====="
nt "🖥 B 机：$BRES"
[ "$NTFAIL" -gt 0 ] && say "  ⚠ 本次 $NTFAIL 条飞书通知投递失败（不影响升级结果，账在 state/work/notify-callsite-fail.jsonl）"
exit $RC
