#!/usr/bin/env bash
# notify.sh — 任务起止/通报：给主公飞书发一条消息
# 用法: bash tools/notify.sh "文本"   (或 export NOTIFY_TARGET 覆盖目标)
set -u
# 2026-11-07 21:45 主公令：维护窗口内一切告警只记录、不推送（告警走同一条线，由本闸门统一裁决）
MAINT_FLAG=/home/j/.openclaw/workspace/state/work/.maintenance
if [ -f "$MAINT_FLAG" ]; then
  _mu=$(awk '{print $1}' "$MAINT_FLAG" 2>/dev/null)
  if [ -n "${_mu:-}" ] && [ "$(date +%s)" -lt "${_mu:-0}" ] && [ "${MAINT_NOTIFY:-0}" != "1" ]; then
    mkdir -p /home/j/.openclaw/workspace/state/alerts
    printf '%s\t%s\n' "$(date '+%F %T')" "$*" >> /home/j/.openclaw/workspace/state/alerts/maintenance-suppressed.log
    exit 0
  fi
fi
TARGET="${NOTIFY_TARGET:-user:ou_74fec7bc81cc6ec6d2b4de1c0967923b}"
# 2026-10-31: feishu open_id 按应用区分 -- maint 应用里主公是 ou_0086..., 主应用才是 ou_74fe...
MAINT_TARGET="user:ou_008693513eb3b36f292fcfaa7a8b57b3"
# ==== 通知去抖/限流闸门（2026-12-11 立；2026-12-16 优化：分源分桶 + important 档放行 + 积压不丢）====
# 桶：管家按 agent；系统脚本（agent 空/unknown）按 sys:<调用脚本名>，不再全挤 unknown 互相触发静音。
_G_SRC=$(tr '\0' '\n' < "/proc/$PPID/cmdline" 2>/dev/null | awk '/\.(sh|py|pyw)$/{n=$0; sub(/.*\//,"",n); print n; exit}')
_G_AGENT="${NOTIFY_AGENT:-${OPENCLAW_AGENT_ID:-${OC_AGENT_ID:-${OC_AGENT:-}}}}"
if [ -z "$_G_AGENT" ]; then
  case "$PWD" in
    */workspace-*) _G_AGENT="$(basename "$PWD" | sed 's/^workspace-//')" ;;
    */openclaw-workspaces/*) _G_AGENT="$(basename "$PWD")" ;;
    */workspace) _G_AGENT="main" ;;
    *) _G_AGENT="${NOTIFY_FROM:-}" ;;
  esac
fi
[ -z "$_G_AGENT" ] && _G_AGENT="unknown"
# 2026-12-19 主公令（静音别误伤）：系统脚本消息单独 sys:<脚本名> 桶，别跟 main 的通知挤一个桶互相静音
if [ -z "${NOTIFY_AGENT:-${OPENCLAW_AGENT_ID:-${OC_AGENT_ID:-${OC_AGENT:-}}}}" ] && [ -n "${_G_SRC:-}" ] && [ "$_G_SRC" != "notify.sh" ]; then
  _G_AGENT="sys:$_G_SRC"
fi
# ── 2026-12-24 主公令：三分类 --class alert|maint|report（警报/维护/播报，互不串门）──
_CLS_GIVEN=0; NOTIFY_CLASS=""; _NARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --class) [ $# -ge 2 ] || { echo "notify.sh: --class 缺少值（alert|maint|report）" >&2; exit 2; }
             NOTIFY_CLASS="$2"; _CLS_GIVEN=1; shift 2;;
    --class=*) NOTIFY_CLASS="${1#--class=}"; _CLS_GIVEN=1; shift;;
    *) _NARGS+=("$1"); shift;;
  esac
done
if [ ${#_NARGS[@]} -gt 0 ]; then set -- "${_NARGS[@]}"; else set --; fi
case "$NOTIFY_CLASS" in ""|alert|maint|report) ;; *) echo "notify.sh: 非法 --class=$NOTIFY_CLASS（只许 alert|maint|report）" >&2; exit 2;; esac
# 级别：--alert/--p0 在闸门前就解析（修旧 bug：CLI --alert 曾被当 normal）；NOTIFY_IMPORTANT=1 → important（只认显式标记）
_G_LEVEL="normal"
for _ga in "$@"; do
  case "$_ga" in --alert|--p0) NOTIFY_ALERT=1; _G_LEVEL="alert" ;; --digest) NOTIFY_DIGEST=1 ;; esac
done
# 显式 --alert/--p0 永远压倒 --class 降级（防真告警被设成 report 漏掉）
if [ "${NOTIFY_ALERT:-0}" = "1" ]; then
  if [ -n "$NOTIFY_CLASS" ] && [ "$NOTIFY_CLASS" != "alert" ]; then
    echo "$(date '+%F %T') CONFLICT --alert overrides --class=$NOTIFY_CLASS: $(printf '%s' "$*" | head -c 120)" >> /home/j/.openclaw/workspace/state/notify/class-conflicts.log
  fi
  NOTIFY_CLASS="alert"
fi
# legacy 未传 class：仅文本显式带 🚨/告警｜/【告警】按 alert，其余按 report；记 unclassified 供迁移核对
if [ -z "$NOTIFY_CLASS" ]; then
  case "$*" in 🚨*|*告警｜*|*【告警】*) NOTIFY_CLASS="alert";; *) NOTIFY_CLASS="report";; esac
  mkdir -p /home/j/.openclaw/workspace/state/notify
  printf '%s\t%s\t%s\n' "$(date '+%F %T')" "$NOTIFY_CLASS" "$(printf '%s' "$*" | head -c 160)" >> /home/j/.openclaw/workspace/state/notify/unclassified.log
fi
[ "$NOTIFY_CLASS" = "alert" ] && NOTIFY_ALERT=1
# 2026-12-19 修：调用方把「--important 文本」整体当一个参数传时，旧代码只认单独的 --important 标记
case "$*" in --important\ *) NOTIFY_IMPORTANT=1 ;; esac
# 2026-12-24：告警分级 1-5 级图标只对 alert 类生效（维护/播报不再被关键词判成 🚨）
_ALV=""
if [ "${NOTIFY_ALERT:-0}" = "1" ]; then
  _ALV="${NOTIFY_LV:-}"
  if [ -z "$_ALV" ]; then _ALV="$(python3 /home/j/.openclaw/workspace/tools/alert-level.py --auto "$*" 2>/dev/null || echo 3)"; fi
  case "$_ALV" in 4|5) NOTIFY_ALERT=1 ;; esac
fi
[ "${NOTIFY_ALERT:-0}" = "1" ] && _G_LEVEL="alert"
if [ "$_G_LEVEL" = "normal" ] && [ "${NOTIFY_IMPORTANT:-0}" = "1" ]; then _G_LEVEL="important"; fi
# 2026-12-20 fix: --digest 只入 21:00 汇总队列，不即时推送 → 不占刷屏额度（曾把 08:00 重启回执静音）
if [ "${NOTIFY_DIGEST:-0}" = "1" ]; then
  [ "$_G_LEVEL" = "alert" ] && { echo "notify.sh: --digest 与 --alert 不能同用" >&2; exit 2; }
  _G_LEVEL="digest"
fi
_G_OUT="$(python3 /home/j/.openclaw/workspace/tools/notify-guard.py --agent "$_G_AGENT" --script "$_G_SRC" --level "$_G_LEVEL" --text "$*" 2>/dev/null)"
_G_ACTION="$(printf '%s\n' "$_G_OUT" | head -n1)"
_G_BUCKET="$(printf '%s\n' "$_G_OUT" | sed -n 's/^BUCKET=//p' | head -n1)"
[ -n "$_G_BUCKET" ] || _G_BUCKET="$_G_AGENT"
if [ "$_G_ACTION" = "dedup" ]; then
  mkdir -p /home/j/.openclaw/workspace/state/alerts
  printf '%s\t[dedup:%s] %s\n' "$(date '+%F %T')" "$_G_BUCKET" "$*" >> /home/j/.openclaw/workspace/state/alerts/dedup-suppressed.log
  exit 0
fi
if [ "$_G_ACTION" = "quota" ]; then
  mkdir -p /home/j/.openclaw/workspace/state/alerts
  printf '%s\t[quota:%s/%s] %s\n' "$(date '+%F %T')" "$_G_BUCKET" "$_G_LEVEL" "$(printf '%s' "$*" | head -c 120)" >> /home/j/.openclaw/workspace/state/alerts/dedup-suppressed.log
  exit 0
fi
if [ "$_G_ACTION" = "mute" ]; then
  _G_NOTICE="$(printf '%s\n' "$_G_OUT" | sed -n 's/^NOTICE=//p')"
  mkdir -p /home/j/.openclaw/workspace/state/alerts
  printf '%s\t[mute:%s] %s\n' "$(date '+%F %T')" "$_G_BUCKET" "$*" >> /home/j/.openclaw/workspace/state/alerts/dedup-suppressed.log
  # 已在静音中（NOTICE 为空）：原文已进 deferred，直接退出
  [ -z "$_G_NOTICE" ] && exit 0
  # 把证据推给果果去处理根因（不打扰主公）；同一条静音通告 30 分钟内只发一次，避免自己把自己刷屏
  _SN=/home/j/.openclaw/workspace/state/alerts/spam-notice.last
  _now=$(date +%s); _last=$(cat "$_SN" 2>/dev/null || echo 0)
  if [ $((_now - _last)) -lt 1800 ]; then
    printf '%s\t[spam-notice-suppressed] %s\n' "$(date '+%F %T')" "$*" >> /home/j/.openclaw/workspace/state/alerts/dedup-suppressed.log
    exit 0
  fi
  mkdir -p /home/j/.openclaw/workspace/state/alerts; echo "$_now" > "$_SN"
  bash /home/j/.openclaw/workspace/tools/agent-msg.sh send main "【刷屏告警】${_G_NOTICE}
最后一条内容：$(printf '%s' "$*" | head -c 300)" >/dev/null 2>&1 || true
  # 系统脚本桶静音不打扰主公（只落账 + 通知果果）
  case "$_G_BUCKET" in sys:*) exit 0 ;; esac
  set -- "$_G_NOTICE ｜ 原内容：$(printf '%s' "$*" | head -c 200)"
fi
# ==== 闸门结束 ====

# 告警优先走独立 webhook（不经过网关），失败再回落网关 CLI

# 用法: NOTIFY_ALERT=1 bash tools/notify.sh "文本"   或   bash tools/notify.sh --alert "文本"

WH=/home/j/.config/feishu-alert-webhook

send_via_webhook() {

  local url payload

  [ -s "$WH" ] || return 1

  url=$(head -n 1 "$WH" | tr -d '\r\n')

  [ -n "$url" ] || return 1

  payload=$(python3 -c 'import json,sys;print(json.dumps({"msg_type":"text","content":{"text":sys.argv[1]}},ensure_ascii=False))' "$1" 2>/dev/null) || return 1

  [ -n "$payload" ] || return 1

  timeout 20 curl -s --max-time 12 -H 'Content-Type: application/json' -d "$payload" "$url" 2>/dev/null | grep -qE '"StatusCode":[[:space:]]*0|"code":[[:space:]]*0'

}

NOTIFY_ALERT="${NOTIFY_ALERT:-0}"
NOTIFY_DIGEST="${NOTIFY_DIGEST:-0}"
if [ "${1:-}" = "--alert" ]; then NOTIFY_ALERT=1; shift; fi
# 2026-11-18 主公令：分级。--p0/--alert=立即推；--digest=P1 进队列 21:00 汇总；默认=普通通告
if [ "${1:-}" = "--p0" ]; then NOTIFY_ALERT=1; shift; fi
if [ "${1:-}" = "--digest" ]; then NOTIFY_DIGEST=1; shift; fi
# 2026-12-17: 显式重要档（来源自己声明，不做文本猜测）
if [ "${1:-}" = "--important" ]; then NOTIFY_IMPORTANT=1; shift; fi
if [ "${NOTIFY_IMPORTANT:-0}" = "1" ]; then :; fi
# 2026-10-31 主公令：所有「通告」默认交给维护管家（account=maint）；--to-owner 可强制回主公
NOTIFY_OWNER=0
if [ "${1:-}" = "--to-owner" ]; then NOTIFY_OWNER=1; shift; fi

# 2026-11-13 修：cron/systemd 的 PATH 里没有 npm-global，写死绝对路径（同一类坑：node-alive-check 报 FileNotFoundError）
OC_BIN=""
for _c in /home/j/.npm-global/bin/openclaw /home/j/.openclaw/tmp/agent-cli/openclaw; do
  [ -x "$_c" ] && { OC_BIN="$_c"; break; }
done
[ -n "$OC_BIN" ] || OC_BIN="$(command -v openclaw 2>/dev/null || echo openclaw)"

ALERT_LEDGER=/home/j/.openclaw/workspace/state/alerts/alerts.jsonl
ledger_alert(){
  # 2026-11-08 告警双审修正：同进程只记一条，防主流程与 webhook 分支双写
  [ "${_ALERT_LEDGER_DONE:-0}" = "1" ] && return 0
  _ALERT_LEDGER_DONE=1
  mkdir -p "$(dirname "$ALERT_LEDGER")"
  {
    flock -x 8
    NOTIFY_SOURCE="${NOTIFY_SOURCE:-unknown}" python3 - "$1" <<'PYL'
import sys,json,datetime,os
p="/home/j/.openclaw/workspace/state/alerts/alerts.jsonl"
rec={"ts":datetime.datetime.now().isoformat(timespec="seconds"),
     "source":os.environ.get("NOTIFY_SOURCE","unknown"),
     "text":sys.argv[1][:500],"delivered":False}
with open(p,"a",encoding="utf-8") as f: f.write(json.dumps(rec,ensure_ascii=False)+"\n")
if os.path.exists(p) and os.path.getsize(p)>2_000_000:
    cut=(datetime.datetime.now()-datetime.timedelta(days=30)).isoformat()
    keep=[]
    for l in open(p,encoding="utf-8").read().splitlines():
        try: keep.append(l if json.loads(l).get("ts","")>=cut else "")
        except Exception: keep.append("")
    with open(p,"w",encoding="utf-8") as f: f.write("\n".join([k for k in keep if k])+"\n")
PYL
  } 8>"$(dirname "$ALERT_LEDGER")/.lock"
}
mark_delivered(){
  python3 - <<'PYD'
import json
p="/home/j/.openclaw/workspace/state/alerts/alerts.jsonl"
try:
    ls=open(p,encoding="utf-8").read().splitlines()
    if ls:
        r=json.loads(ls[-1]); r["delivered"]=True
        ls[-1]=json.dumps(r,ensure_ascii=False)
        open(p,"w",encoding="utf-8").write("\n".join(ls)+"\n")
except Exception: pass
PYD
}
send_via_webhook_alert(){
  ledger_alert "$MSG"
  if send_via_webhook "【告警】$MSG"; then mark_delivered; return 0; fi
  return 1
}

MSG="$*"
# 2026-12-19 修：剥掉字面量 --important 前缀（级别已在上面置位）
case "$MSG" in --important\ *) MSG="${MSG#--important }" ;; esac
# 2026-12-16：静音/限额期被吞的积压（满 10 分钟）顺带补发，不丢有用信息
if [ "${NOTIFY_DIGEST:-0}" != "1" ] && [ -n "${MSG:-}" ] && [ "${NOTIFY_NOFLUSH:-0}" != "1" ]; then
  _G_FLUSH="$(python3 /home/j/.openclaw/workspace/tools/notify-guard.py --flush-due --bucket "$_G_BUCKET" --limit 10 2>/dev/null)"
  [ -n "$_G_FLUSH" ] && MSG="$_G_FLUSH

$MSG"
fi

# ── 2026-11-01 主公令：每条告警/通报必须写明「出处」与「归属管家」──
# 注意：NOTIFY_OWNER 是脚本内部投递开关(0/1)，勿复用；这里用 NOTIFY_FROM / NOTIFY_BELONG
# 用法：NOTIFY_FROM=maint NOTIFY_BELONG=backup bash tools/notify.sh --alert "文本"
if [ "${NOTIFY_NOFOOTER:-0}" != "1" ] && [ -n "$MSG" ]; then
  _FROMREF="${NOTIFY_FROM:-${OPENCLAW_AGENT_ID:-}}"
  _BELONGREF="${NOTIFY_BELONG:-$_FROMREF}"
  case "$_FROMREF" in
    maint) _srcl="维护管家(maint)" ;;
    backup) _srcl="备份管家(backup)" ;;
    work) _srcl="干活管家(work)" ;;
    model) _srcl="模型管家(model)" ;;
    calendar) _srcl="日程管家(calendar)" ;;
    wealth) _srcl="理财管家(wealth)" ;;
    security) _srcl="安防管家(security)" ;;
    main) _srcl="果果(main)" ;;
    "") _cmdline=$(tr '\0' ' ' < /proc/$PPID/cmdline 2>/dev/null)
        _scr=$(printf '%s' "$_cmdline" | awk '{for(i=1;i<=NF;i++) if($i ~ /\.py$/){print $i; exit}}')
        if [ -n "$_scr" ]; then _srcl=$(basename "$_scr")·自动; else _pn=$(cat /proc/$PPID/comm 2>/dev/null); _srcl="${_pn:-unknown}·自动"; fi ;;
    *) _srcl="$_FROMREF" ;;
  esac
  case "$_BELONGREF" in
    maint) _ownl="维护管家(maint)" ;;
    backup) _ownl="备份管家(backup)" ;;
    work) _ownl="干活管家(work)" ;;
    model) _ownl="模型管家(model)" ;;
    calendar) _ownl="日程管家(calendar)" ;;
    wealth) _ownl="理财管家(wealth)" ;;
    security) _ownl="安防管家(security)" ;;
    main) _ownl="果果(main)" ;;
    "") _ownl="未标注" ;;
    *) _ownl="$_BELONGREF" ;;
  esac
  MSG="$MSG
—— 出处：$_srcl｜归属：$_ownl"
fi
# ── 2026-12-10 主公令：统一消息格式（图标/标题/要点/来源行）──
if [ "${NOTIFY_NOFOOTER:-0}" != "1" ] && [ -n "$MSG" ]; then
  _NMSG=$(printf '%s' "$MSG" | python3 /home/j/.openclaw/workspace/tools/notify-normalize.py "${_srcl:-自动脚本}" "${_ownl:-未标注}" "${NOTIFY_CLASS:-report}" 2>/dev/null)
  [ -n "$_NMSG" ] && MSG="$_NMSG"
fi
# 2026-12-19 主公令：按级别补 🚨 图标前缀（1 级 🚨 … 5 级 🚨🚨🚨🚨🚨）
if [ -n "${_ALV:-}" ]; then
  _PMSG="$(python3 /home/j/.openclaw/workspace/tools/alert-level.py --prefix "$_ALV" "$MSG" 2>/dev/null || true)"
  [ -n "$_PMSG" ] && MSG="$_PMSG"
fi
if [ "${NOTIFY_DRY:-0}" = "1" ]; then printf '%s\n' "$MSG"; exit 0; fi
# ── 额度页登录类噪音拦截（2026-11-07 主公令）──
# 判定：同时出现「额度页」和 登录/login/扫码 → 纯噪音，只记日志不推送
case "$MSG" in
  *额度页*)
    case "$MSG" in
      *登录*|*login*|*扫码*|*扩展已连接*)
        echo "$(date '+%F %T') suppressed-quota-login: ${MSG:0:80}" >> /home/j/.openclaw/workspace/state/notify-queue.log
        exit 0;;
    esac;;
esac

# --- 2026-12-05 探活抖动降噪（主公 12-04 23:51 截图投诉刷屏）---
# 现象：每次闪断成对推 [运维自救] 探活失败(第1次) + 已恢复；网关 PID 未变，实际没重启。
# 根因：探活 10s 超时 < 事件循环 60-105s 卡顿 => 误判。
# 处置：单次失败不推（真故障由 WSL 看门狗三连击推）；无对应失败的恢复也不推。留档 notify-queue.log。
_SQ=/home/j/.openclaw/workspace/state/notify-queue.log
case "$MSG" in
  *运维自救*探活失败*)
    echo "$(date '+%F %T') suppressed-selfheal-fail: ${MSG:0:90}" >> "$_SQ"; exit 0;;
esac
case "$MSG" in
  *运维自救*已恢复*)
    echo "$(date '+%F %T') suppressed-selfheal-recover: ${MSG:0:90}" >> "$_SQ"; exit 0;;
esac

# 2026-11-01: 干跑，只打印最终消息体不发（验证出处/归属格式用）
if [ "${NOTIFY_DRYRUN:-0}" = "1" ]; then printf '%s\n' "$MSG"; exit 0; fi

# ── 2026-11-30 批次1：投递失败结构化落账（maint 方案 v1，果果评审通过）──
# 人读账 state/notify-fail.log 保留；这里再加机器账 state/work/notify-fail.jsonl
# 字段：ts/kind(alert|digest|notify)/target/account/rc/err160/text500/source
_notify_kind(){ if [ "${NOTIFY_ALERT:-0}" = "1" ]; then echo alert; elif [ "${NOTIFY_DIGEST:-0}" = "1" ]; then echo digest; else echo notify; fi; }
notify_fail_log(){
  local rc="$1" err="$2" jf
  jf=/home/j/.openclaw/workspace/state/work/notify-fail.jsonl
  mkdir -p "$(dirname "$jf")" 2>/dev/null
  python3 - "$jf" "$rc" "$err" "$(_notify_kind)" "${TARGET:-}" "${ACC:-}" "${MSG:-}" "${NOTIFY_FROM:-${NOTIFY_SOURCE:-}}" <<'PY' 2>/dev/null
import json,sys,datetime,os,fcntl
jf,rc,err,kind,target,acc,msg,src=sys.argv[1:9]
rec={"ts":datetime.datetime.now().isoformat(timespec="seconds"),"kind":kind,"target":target,
     "account":acc,"rc":int(rc) if str(rc).lstrip("-").isdigit() else rc,
     "err":err[:160],"text":msg[:500],"source":src}
try:
    d=os.path.dirname(jf)
    if d: os.makedirs(d,exist_ok=True)
    if os.path.exists(jf) and os.path.getsize(jf)>2*1024*1024:
        os.replace(jf,jf+".1")
    with open(jf,"a",encoding="utf-8") as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        f.write(json.dumps(rec,ensure_ascii=False)+"\n")
        fcntl.flock(f,fcntl.LOCK_UN)
except Exception:
    pass
PY
}
# 测试钩子：NOTIFY_FORCE_FAIL=1 强制走失败分支（不真发、不进 webhook），供验收注入
if [ "${NOTIFY_FORCE_FAIL:-0}" = "1" ]; then
  echo "$(date '+%F %T') notify forced-fail: ${MSG:0:60} | rc=99 err=forced-fail(NOTIFY_FORCE_FAIL=1)" >> /home/j/.openclaw/workspace/state/notify-fail.log
  notify_fail_log 99 "forced-fail(NOTIFY_FORCE_FAIL=1)"
  if [ "${NOTIFY_LENIENT:-0}" = "1" ]; then exit 0; fi
  exit 3
fi

# ── 静默窗(04:00–06:05)不丢消息：入队，06:10 由 notify-flush.sh 重放（P1 2026-10-26）──
QDIR=/home/j/.openclaw/workspace/state/notify-queue
enqueue() {
  mkdir -p "$QDIR" 2>/dev/null || return 1
  local ts f
  ts=$(date '+%Y%m%d-%H%M%S')-$$
  f="$QDIR/$ts.json"
  python3 - "$f" "${NOTIFY_ALERT:-0}" "$TARGET" "$MSG" "${_G_AGENT:-unknown}" "${NOTIFY_ACCOUNT:-}" <<'PY' || return 1
import json,sys,datetime
f,alert,target,msg,agent,account=sys.argv[1:7]
json.dump({"ts":datetime.datetime.now().isoformat(timespec="seconds"),
           "alert":1 if str(alert)=="1" else 0,
           "target":target,"message":msg,"agent":agent,"account":account},open(f,"w",encoding="utf-8"),ensure_ascii=False)
PY
  return 0
}
if [ "${NOTIFY_NOQUEUE:-0}" != "1" ] && [ -n "$MSG" ] \
   && python3 /home/j/.openclaw/workspace/tools/quiet_window.py >/dev/null 2>&1; then
  if [ "${NOTIFY_ALERT:-0}" = "1" ] && send_via_webhook_alert >/dev/null 2>&1; then
    exit 0
  fi
  if enqueue; then
    echo "$(date '+%F %T') quiet-window queued: ${MSG:0:60}" >> /home/j/.openclaw/workspace/state/notify-queue.log
    exit 0
  fi
  # 入队失败则继续尝试直发（宁可重试也别丢）
fi
[ -z "$MSG" ] && exit 0
# 2026-10-17 修：CLI/网关 RPC 偶发挂死会把调用方一起拖死（表现为 cron command error with no output）。
# 加硬超时，失败只记账，绝不让调用方阻塞。
# 2026-11-02 主公令：告警一律走「果果告警」（主应用/独立 webhook）；维护管家只收报告，不收警报
ALERT_PENDING=0
[ "$NOTIFY_ALERT" = "1" ] && ALERT_PENDING=1 && ledger_alert "$MSG"
SENT=0
if [ "$NOTIFY_DIGEST" = "1" ]; then
  _norm=$(printf "%s" "$MSG" | sed -E 's/[0-9]{4}-[0-9]{2}-[0-9]{2}//g; s/[0-9]{1,2}:[0-9]{2}(:[0-9]{2})?//g; s/[0-9]+//g')
  _k=$(printf "%s" "$_norm" | sha256sum | cut -c1-16)
  python3 /home/j/.openclaw/workspace/tools/alert-digest-add.py "$_k" "$MSG" >/dev/null 2>&1
  echo "$(date "+%F %T") digest-queued($_k) ${MSG:0:50}" >> /home/j/.openclaw/workspace/state/alerts/digest.log
  exit 0
fi

if [ "$ALERT_PENDING" = "1" ]; then
  # 2026-11-02 双审新增：告警冷却——同一文本 20 分内只发一次，防 flapping 刷屏
  ALERT_COOLDOWN=${NOTIFY_ALERT_COOLDOWN:-1200}
  if [ "$ALERT_COOLDOWN" -gt 0 ] 2>/dev/null; then
      _norm=$(printf "%s" "$MSG" | sed -E 's/[0-9]{4}-[0-9]{2}-[0-9]{2}//g; s/[0-9]{1,2}:[0-9]{2}(:[0-9]{2})?//g; s/[0-9]+//g')
    _h=$(printf '%s' "$_norm" | sha256sum | cut -c1-16)
    _kf=/home/j/.openclaw/workspace/state/alerts/.cooldown
    _now=$(date +%s)
    _last=$(awk -v k="$_h" '$1==k{print $2}' "$_kf" 2>/dev/null | tail -1)
    if [ -n "${_last:-}" ] && [ $(( _now - _last )) -lt "$ALERT_COOLDOWN" ]; then
      echo "$(date '+%F %T') cooldown-skip($_h) ${MSG:0:60}" >> /home/j/.openclaw/workspace/state/alerts/cooldown.log
      exit 0
    fi
    mkdir -p "$(dirname "$_kf")" 2>/dev/null
    { flock -x 9; awk -v k="$_h" '$1!=k' "$_kf" 2>/dev/null; echo "$_h $_now"; } 9>"$_kf.lock" > "$_kf.t" 2>/dev/null && mv -f "$_kf.t" "$_kf" 2>/dev/null
  fi
  # ① 先走独立 webhook（不经网关，最抵故障）
  if send_via_webhook_alert >/dev/null 2>&1; then exit 0; fi
  # 2026-11-22 主公令：告警不准混进主公与果果的私聊。
  # webhook（果果告警群）不通时改投维护管家通道，绝不回落主公 DM。
  ACC="maint"
  [ -z "${NOTIFY_TARGET:-}" ] && TARGET="$MAINT_TARGET"
else
  ACC="${NOTIFY_ACCOUNT-maint}"
  [ "$NOTIFY_OWNER" = "1" ] && ACC=""
  if [ "$ACC" = "maint" ] && [ -z "${NOTIFY_TARGET:-}" ]; then TARGET="$MAINT_TARGET"; fi
fi
if [ -n "$ACC" ]; then
  # 2026-11-08 修：单次发送实测 ~12s，同一分钟多个任务并发时会被挤爆；超时 45→90 秒，并重试一次
  for _try in 1 2; do
    timeout 90 "$OC_BIN" message send --channel feishu --account "$ACC" --target "$TARGET" --message "$MSG" >/dev/null 2>&1 && { SENT=1; break; }
    [ "$_try" = 1 ] && sleep 3
  done
  [ "$SENT" = "1" ] && mark_delivered
  [ "$SENT" = "1" ] && printf '{"ts":"%s","account":"%s","msg":"%s"}\n' "$(date '+%F %T')" "$ACC" "$(printf '%s' "$MSG" | head -c 200 | tr '\n' ' ')" >> /home/j/.openclaw/workspace/state/work/maint-notices.jsonl
fi
FAILED=0
if [ "$SENT" != "1" ]; then
  _ef=/tmp/.notify-err.$$
  timeout 90 "$OC_BIN" message send --channel feishu --target "$TARGET" --message "$MSG" >/dev/null 2>"$_ef"
  _rc=$?
  if [ "$_rc" != "0" ]; then
    _err=$(tail -2 "$_ef" 2>/dev/null | tr '\n' ' ' | head -c 160)
    echo "$(date '+%F %T') notify failed/timeout: ${MSG:0:60} | rc=$_rc err=${_err:-none}" >> /home/j/.openclaw/workspace/state/notify-fail.log
    notify_fail_log "$_rc" "${_err:-none}"
    FAILED=1
    # 2026-12-07 修（maint 13:25 上报：08:03/08:07 两条告警因 sqlite 离线维护静默丢）
    # CLI 走网关状态库，维护锁期间必挂；此时改用不经网关的独立 webhook 兜底
    case "$_err" in
      *"offline maintenance"*|*sqlite*|*SQLITE*|*busy*|*locked*)
        if [ -n "${WH:-}" ] && [ -s "${WH:-/nonexistent}" ]; then
          if send_via_webhook "$MSG" >/dev/null 2>&1; then
            echo "$(date '+%F %T') notify recovered via webhook (sqlite lock): ${MSG:0:60}" >> /home/j/.openclaw/workspace/state/notify-fail.log
            mark_delivered
            FAILED=0
          fi
        fi;;
      *"does not support action send"*|*"no Gateway listener"*|*"could not complete message.action"*)
        # 2026-12-20 修（反复故障：08:00 重启窗 08:01-08:10 feishu 外发连败 4 天）：
        # 网关刚起/未就绪时 CLI 报 INVALID_REQUEST；改为入队，由 notify-flush 补发（重启窗收尾也会立刻 flush）
        if enqueue; then
          echo "$(date '+%F %T') notify failed → 已入队待补发（网关未就绪）: ${MSG:0:60}" >> /home/j/.openclaw/workspace/state/notify-fail.log
          FAILED=0
        fi;;
    esac
  fi
  rm -f "$_ef"
fi
# 2026-11-03：严格模式，供需要"确认送达"的调用方（开机回执等）判断真实结果；默认仍 exit 0 不影响既有调用方
# 2026-11-30 批次1：默认严格——投递失败 exit 3（专码，与业务失败 1 区分）
# 逃生门 NOTIFY_LENIENT=1 只给"成功通告"类调用方（告警类仍按失败处理）
if [ "$FAILED" = "1" ]; then
  if [ "${NOTIFY_LENIENT:-0}" = "1" ] && [ "${NOTIFY_ALERT:-0}" != "1" ]; then exit 0; fi
  exit 3
fi
exit 0
