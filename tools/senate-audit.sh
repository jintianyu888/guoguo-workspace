#!/bin/bash
# senate-audit.sh v2.0 — daily independent audit by a rotating senator. Read-only, evidence-based.
# v2 (2026-12-22) 防单元超时硬杀改造（双审 zhipu+qwen4 均判「需修改」，修改点全采后落地）：
#   1) 全局预算闸：SECONDS+pre+ATTEMPT_TIMEOUT<=HARD_BUDGET 才开新尝试（先查再睡，zhipu 语义版），
#      单元最坏 1750s+收尾 内自行结束，绝不再被 TimeoutStartSec=1800 SIGTERM 硬杀。
#   2) 常量实测背书：健康单次尝试 147–756s（audit.log 12-11..12-19），ATTEMPT_TIMEOUT=820。
#   3) 4xx 按状态码分类：400/404/413/422 立即跳座位；429 等 60s；5xx 等 30s；rc=124 等 90s。
#   4) ollama 席位 pack 超 local_pack_limit_chars 直接跳过（防 400 上下文超限白烧预算）。
#   5) 缺报降级：exit 0 + MISSING 哨兵 + notify.sh 告警；单元不再 failed 挂红，缺报由告警线接手。
#   6) flock 防重入；timeout -k 30 防吞信号；EXIT trap 清子进程；
#      smoke：SENAUDIT_OC/SENAUDIT_NOTIFY/常量/SENAUDIT_LOG/SENAUDIT_REPORT 可环境覆盖。
#   回滚：还原同目录 .bak-<时间戳>（单元文件与 timer 未动过）。
set -uo pipefail
WS=/home/j/.openclaw/workspace
OC_BIN=${SENAUDIT_OC:-/home/j/.npm-global/bin/openclaw}
NOTIFY=${SENAUDIT_NOTIFY:-$WS/tools/notify.sh}
ATTEMPT_TIMEOUT=${SENAUDIT_ATTEMPT_TIMEOUT:-820}
BACKOFF_RETRY=${SENAUDIT_BACKOFF_RETRY:-90}
BACKOFF_429=${SENAUDIT_BACKOFF_429:-60}
BACKOFF_5XX=${SENAUDIT_BACKOFF_5XX:-30}
HARD_BUDGET=${SENAUDIT_HARD_BUDGET:-1750}
D=$(date +%F)
MODE=${1:-run}
LOG=${SENAUDIT_LOG:-$WS/state/senate/audit.log}
mkdir -p $WS/state/senate $WS/state/work/senate-audit
REPORT=${SENAUDIT_REPORT:-$WS/state/work/senate-audit/$D.md}
MISSING=${SENAUDIT_MISSING:-$WS/state/senate/MISSING-$D}

# 防重入（手动补跑与 21:40 timer 撞车时，后来者直接让路）
exec 9>$WS/state/senate/.audit.lock
flock -n 9 || { echo "[$(date '+%F %T')] LOCKED another audit running, exit" >> "$LOG"; exit 0; }
# EXIT 清直系子进程（防遗留 OC/超时子进程占资源）
trap 'pkill -P $$ 2>/dev/null' EXIT

SEAT_MODEL=$(python3 - <<'PY'
import json, os, datetime
rot = json.load(open('/home/j/.openclaw/workspace/state/senate/rotation.json'))
w = int(datetime.datetime.now().strftime('%w'))
key = rot['roster'][w % len(rot['roster'])]
if key == 'random':
    pool = rot['random_pool']
    key = pool[int.from_bytes(os.urandom(1), 'big') % len(pool)]
print(key + '|' + rot['seats'].get(key, rot['seats'][rot['fallback']]))
PY
)
SEAT=${SEAT_MODEL%%|*}
MODEL=${SEAT_MODEL##*|}

if [ -n "${SEAT_FORCE:-}" ]; then
  MODEL=$(python3 -c "import json;print(json.load(open('$WS/state/senate/rotation.json'))['seats'].get('$SEAT_FORCE',''))")
  [ -n "$MODEL" ] || { echo "[$(date '+%F %T')] bad SEAT_FORCE=$SEAT_FORCE" >> "$LOG"; exit 2; }
  SEAT="forced-$SEAT_FORCE"
fi
echo "[$(date '+%F %T')] seat=$SEAT model=$MODEL mode=$MODE" >> "$LOG"

if [ "$MODE" = "dry" ]; then echo "seat=$SEAT model=$MODEL"; exit 0; fi

PACK=${SENAUDIT_PACK:-$WS/state/senate/pack-$D.md}
if [ -z "${SENAUDIT_SKIP_PACK:-}" ] || [ ! -f "$PACK" ]; then
  python3 $WS/tools/senate-pack.py $PACK >> "$LOG" 2>&1 || { echo "[$(date '+%F %T')] pack FAILED" >> "$LOG"; exit 3; }
fi
PACK_CHARS=$(wc -c < "$PACK" 2>/dev/null || echo 0)
LOCAL_LIMIT=$(python3 -c "import json;print(json.load(open('$WS/state/senate/rotation.json')).get('local_pack_limit_chars',0))")
echo "[$(date '+%F %T')] PRELUDE elapsed=${SECONDS}s pack_chars=$PACK_CHARS local_limit=$LOCAL_LIMIT" >> "$LOG"

PROMPT=${SENAUDIT_PROMPT:-$WS/state/senate/prompt-$D.md}
cat > $PROMPT <<'PROMPTEOF'
你是本机独立审计议员。今天你审计「果果」的决策与工作，以及五大管家（maint/backup/model/work/hermess）的每日自审。

## 身份与边界
- 你不属于被审计方，不参与执行。只读：不修改文件、不重启服务、不对外发送。
- 你没有工具权限，只能基于下面给出的证据包做判断。

## 输入
证据包（原始件，不是别人写的自评）在文件里，请先读：__PACK__
包内含：近 24h 工作日志、未结任务、提案台账、重启日志、失败单元、告警、五大管家自审原文、定时任务投递状态、闭环缺口扫描。

## 审计要求
1. 只以证据包为准。重点找四类问题：说了做了但无证据；有产出无落地；有落地无验收；自审自查同一人。
2. 每条发现必须带证据（引原始行或文件名 + 关键片段）。无证据的判断直接删掉。
3. 分级：P0 数据/安全/不可逆；P1 已发生可修；P2 机制漏洞；P3 改进建议。
4. 必须写出「果果可能没意识到的盲点」至少 2 条，这是本次审计的核心价值。
5. 不要复述证据包，不要夸奖，不要给总分。

## 输出
直接输出报告正文（Markdown，从第一行开始，不要前言，不要用代码围栏包住整篇）：
# 议员审计 __DATE__（席位：__SEAT__）
## 结论（三行以内）
## 发现（P0→P3，每条：问题 / 证据 / 影响 / 建议动作）
## 被审计方可能漏掉的盲点（至少 2 条）
## 需主公拍板（有则列，无则写「无」）
PROMPTEOF

sed -i "s|__PACK__|$PACK|" $PROMPT
sed -i "s|__SEAT__|$SEAT|g" $PROMPT
sed -i "s|__DATE__|$D|" $PROMPT

# 回退座位候选
FB_SEAT=$(python3 -c "import json;print(json.load(open('$WS/state/senate/rotation.json'))['fallback'])")
FB_MODEL=$(python3 -c "import json;print(json.load(open('$WS/state/senate/rotation.json'))['seats']['$FB_SEAT'])")

can_attempt() {  # $1=本次尝试前还要 sleep 的秒数；语义化闸门（先查再睡，免疫顺序重构）
  (( SECONDS + ${1:-0} + ATTEMPT_TIMEOUT <= HARD_BUDGET ))
}

seat_slug() { echo "$1" | tr -c 'a-zA-Z0-9' '-'; }

classify_backoff() {  # $1=rc $2=尝试前 LOG 行数；输出等待秒数或 SKIP
  local rc="$1" start="$2" status
  if [ "$rc" -eq 124 ]; then echo "$BACKOFF_RETRY"; return; fi
  status=$(awk -v s="$start" 'NR>s' "$LOG" 2>/dev/null | grep -oE '\|[ ]?[0-9]{3}' | tail -1 | grep -oE '[0-9]{3}')
  case "$status" in
    400|404|413|422) echo SKIP ;;
    429) echo "$BACKOFF_429" ;;
    5??) echo "$BACKOFF_5XX" ;;
    *) echo "$BACKOFF_RETRY" ;;
  esac
}

PENDING_BACKOFF=0
run_once() {  # $1=tag $2=model；0=出报告 1=座位失败可换 2=座位不可重试(4xx)
  local tag="$1" model="$2" attempt=1 rc sz start backoff slug
  slug=$(seat_slug "$tag")
  while [ $attempt -le 2 ]; do
    if ! can_attempt "$PENDING_BACKOFF"; then
      echo "[$(date '+%F %T')] GATE elapsed=${SECONDS}s seat=$tag attempt=$attempt skip (budget pre=$PENDING_BACKOFF need=$ATTEMPT_TIMEOUT)" >> "$LOG"
      return 1
    fi
    if [ "$PENDING_BACKOFF" -gt 0 ]; then sleep "$PENDING_BACKOFF"; fi
    PENDING_BACKOFF=0
    start=$(wc -l < "$LOG")
    env -u OPENCLAW_SHELL -u OPENCLAW_CLI -u OPENCLAW_SYSTEMD_UNIT -u OPENCLAW_GATEWAY_SERVICE_PID \
      timeout -k 30 "$ATTEMPT_TIMEOUT" "$OC_BIN" agent --agent maint \
      --session-key "agent:maint:senate-$D-$slug-a$attempt" --model "$model" \
      --message-file "$PROMPT" > "$REPORT" 2>> "$LOG"
    rc=$?
    sz=$(stat -c %s "$REPORT" 2>/dev/null || echo 0)
    if [ "$sz" -gt 600 ]; then
      echo "[$(date '+%F %T')] OK seat=$tag a$attempt bytes=$sz elapsed=${SECONDS}s" >> "$LOG"
      return 0
    fi
    backoff=$(classify_backoff "$rc" "$start")
    if [ "$backoff" = "SKIP" ]; then
      echo "[$(date '+%F %T')] attempt $attempt rc=$rc bytes=$sz 4xx-nonretryable -> skip seat $tag elapsed=${SECONDS}s" >> "$LOG"
      return 2
    fi
    echo "[$(date '+%F %T')] attempt $attempt rc=$rc bytes=$sz retrying in ${backoff}s elapsed=${SECONDS}s" >> "$LOG"
    PENDING_BACKOFF=$backoff
    attempt=$((attempt+1))
  done
  return 1
}

RC=1
USED_SEAT=""
if [ "$LOCAL_LIMIT" -gt 0 ] && [ "$PACK_CHARS" -gt "$LOCAL_LIMIT" ] && [[ "$MODEL" == ollama/* ]]; then
  echo "[$(date '+%F %T')] SKIP seat=$SEAT pack=$PACK_CHARS > local_pack_limit_chars=$LOCAL_LIMIT -> straight to fallback" >> "$LOG"
else
  if run_once "$SEAT" "$MODEL"; then RC=0; USED_SEAT="$SEAT"; fi
fi
if [ "$RC" -ne 0 ] && [ -n "$FB_MODEL" ] && [ "$MODEL" != "$FB_MODEL" ]; then
  echo "[$(date '+%F %T')] seat $SEAT failed, switch to fallback $FB_SEAT" >> "$LOG"
  PENDING_BACKOFF=0  # 换座位不睡，立即给回退一次机会
  if run_once "fallback-$FB_SEAT" "$FB_MODEL"; then RC=0; USED_SEAT="fallback-$FB_SEAT"; fi
fi

SZ=$(stat -c %s "$REPORT" 2>/dev/null || echo 0)
if [ "$SZ" -gt 600 ]; then
  echo "[$(date '+%F %T')] DONE seat=$USED_SEAT bytes=$SZ elapsed=${SECONDS}s" >> "$LOG"
  rm -f "$MISSING"
  exit 0
fi
echo "[$(date '+%F %T')] DEGRADED NO REPORT elapsed=${SECONDS}s -> sentinel+notify" >> "$LOG"
touch "$MISSING"
bash "$NOTIFY" "🚨🚨 议员审计缺报｜$D 主/回退座位均未产出（预算闸内干净退出 elapsed=${SECONDS}s，单元不挂 failed）｜明细 state/senate/audit.log｜今晚 21:40 timer 自动重试" >/dev/null 2>&1 || true
exit 0
