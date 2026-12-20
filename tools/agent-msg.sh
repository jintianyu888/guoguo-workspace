#!/usr/bin/env bash
# agent-msg.sh v2 (2026-12-11 主公令「负责把与各个管家沟通的渠道做好」)
# 目标：文件投递（不丢） + 主动唤醒（不烂在目录） + 回执可查（不说「应该收到了」）
# 用法:
#   agent-msg.sh whoami
#   agent-msg.sh send <收件人> <正文> [--no-wake]   # 默认投文件后唤醒对方；--no-wake 只落文件
#   agent-msg.sh list <收件人>
#   agent-msg.sh read <收件人> <文件名>
#   agent-msg.sh ack  <收件人> <文件名>
#   agent-msg.sh status <收件人> <文件名>           # pending | acked
#   agent-msg.sh sweep [--age 0] [--wake]           # 全管家未读扫描（零 token，不看内容）
set -uo pipefail
REG=/home/j/.openclaw/state/agents-registry.json
IDX=/home/j/.openclaw/state/agent-msg-index.jsonl
DELIV=/home/j/.openclaw/workspace/state/work/agent-msg-delivery.jsonl
# 2026-12-12 修：以前凡未显式设 AGENT_ID 的管家发件一律署名 main（maker 已踩坑）。
# 现按��定顺序推断：显式 AGENT_ID > 工作目录/project 路径推断 > main。
infer_self() {
  local d="${OPENCLAW_WORKSPACE:-$PWD}"
  case "$d" in
    */openclaw-workspaces/*) d="${d#*/openclaw-workspaces/}"; printf '%s' "${d%%/*}"; return;;
    */.openclaw/workspace-*) d="${d##*/.openclaw/workspace-}"; printf '%s' "${d%%/*}"; return;;
    */.openclaw/workspace) printf 'main'; return;;
  esac
  printf 'main'
}
SELF="${AGENT_ID:-$(infer_self)}"
cmd="${1:-whoami}"; shift || true

ws_of() {
  python3 - "$REG" "$1" <<'PY'
import json,sys
try:
    reg=json.load(open(sys.argv[1]))
except Exception:
    print(""); raise SystemExit(0)
print(reg.get(sys.argv[2],""))
PY
}

log_deliv() {  # ts from to file wake unit rc
  mkdir -p "$(dirname "$DELIV")"
  printf '{"ts":"%s","from":"%s","to":"%s","file":"%s","wake":"%s","unit":"%s","rc":"%s"}\n' \
    "$(date '+%FT%T')" "$2" "$3" "$4" "$5" "$6" "$7" >> "$DELIV"
}

wake() {  # to file
  local to="$1" f="$2" unit payload skey
  skey=$(python3 - "$to" <<'PY' 2>/dev/null || true
import json,sys
try:
    m=json.load(open('/home/j/.openclaw/workspace/state/coord/wake-targets.json'))
except Exception:
    m={}
print(m.get(sys.argv[1],''))
PY
)
  [ -n "$skey" ] || skey="agent:$to:main"
  unit="oc-msgwake-$(echo "$to" | tr -c 'a-zA-Z0-9' '-')-$(date +%H%M%S)-$$-$RANDOM"
  payload="/tmp/oc-wake-$unit.md"
  {
    echo "【果果通道·自动唤醒】你的 inbox 有新件：$f"
    echo
    echo "按 AGENTS.md「开工第一件事」先处理收件箱："
    echo "  bash /home/j/.openclaw/workspace/tools/agent-msg.sh read $to $f"
    echo "处理完："
    echo "  bash /home/j/.openclaw/workspace/tools/agent-msg.sh ack $to $f"
    echo
    echo "（这条不是新任务，只提醒你收件；正文以 inbox 文件为准。）"
    echo
    echo "注：同发件人更早的未读件可能已被后续结论取代，按「最新结论优先」判断；拿不准先 list 一遍。"
  } > "$payload"
  if ! command -v systemd-run >/dev/null 2>&1; then
    echo "WAKE_ERR: no systemd-run"; return 3
  fi
  systemd-run --user --unit "$unit" --collect --quiet --no-block \
    -p Type=oneshot -p Nice=10 \
    /usr/bin/env bash -lc "openclaw agent --agent '$to' --session-key '$skey' --message-file '$payload' --timeout 600 >/tmp/$unit.log 2>&1" \
    >/dev/null 2>&1
  local rc=$?
  echo "$unit:$rc"
}

case "$cmd" in
  whoami)
    python3 - "$REG" <<'PY'
import json,sys
reg=json.load(open(sys.argv[1]))
for k in sorted(reg): print(f"{k:16s} {reg[k]}")
PY
    ;;
  send)
    to="${1:?收件人}"; shift; WAKE=1; PRIO=NORMAL; TYPE=""
    args=()
    for a in "$@"; do
      case "$a" in
        --no-wake) WAKE=0 ;;
        --prio=high) PRIO=HIGH ;;
        --type=task|--type=reply|--type=fyi) TYPE="${a#--type=}" ;;
        --type) NEXT_TYPE=1 ;;
        task|reply|fyi)
          if [ "${NEXT_TYPE:-0}" = "1" ]; then TYPE="$a"; NEXT_TYPE=0; else args+=("$a"); fi ;;
        *) args+=("$a") ;;
      esac
    done
    if [ -z "$TYPE" ]; then
      # 默认 fyi；正文以「回」开头视为 reply（只作显示，不自动建任务）
      case "${args[0]:-}" in 回*|回：*|回:*) TYPE="reply" ;; *) TYPE="fyi" ;; esac
    fi
    body="${args[*]}"
    WS=$(ws_of "$to")
    if [ -z "$WS" ]; then echo "ERR: 未知管家 $to"; exit 2; fi
    mkdir -p "$WS/inbox"
    ts=$(date '+%Y%m%d-%H%M%S')
    f="$WS/inbox/${ts}-${SELF}.md"
    {
      echo "# 来自 ${SELF} · $(date '+%F %T') · PRIO:${PRIO} · TYPE:${TYPE}"
      echo
      echo "$body"
    } > "$f"
    # 落盘自检：写进去不算送达
    [ -s "$f" ] || { echo "ERR: 写入失败 $f"; exit 3; }
    base=$(basename "$f")
    sha=$(sha256sum "$f" | cut -c1-16)
    printf '{"ts":"%s","from":"%s","to":"%s","file":"%s","sha16":"%s"}\n' \
      "$(date '+%FT%T')" "$SELF" "$to" "$f" "$sha" >> "$IDX"
    echo "OK -> $f"
    if [ "$WAKE" = "1" ]; then
      out=$(wake "$to" "$base"); rc="${out##*:}"; unit="${out%%:*}"
      log_deliv x "$SELF" "$to" "$base" "systemd-run" "$unit" "$rc"
      if [ "$rc" = "0" ]; then echo "WAKE -> $unit（已排队，处理结果看 ack）"
      else echo "WAKE_ERR rc=$rc（文件已落，可手动重发唤醒）"; fi
    else
      log_deliv x "$SELF" "$to" "$base" "none" "-" "skipped"
    fi
    echo "TRACK: bash tools/agent-msg.sh status $to $base"
    ;;
  list)
    to="${1:?收件人}"; WS=$(ws_of "$to")
    [ -d "$WS/inbox" ] || { echo "空"; exit 0; }
    n=0
    for f in "$WS"/inbox/*; do
      [ -e "$f" ] || continue
      b="${f##*/}"
      case "$b" in .*|_*) continue;; esac
      printf '%s\n' "$b"
      n=$((n+1)); [ "$n" -ge 20 ] && break
    done
    ;;
  read)
    to="${1:?收件人}"; f="${2:?文件名}"; WS=$(ws_of "$to")
    [ -f "$WS/inbox/$f" ] || { echo "ERR: 无此文件"; exit 2; }
    cat "$WS/inbox/$f"
    ;;
  ack)
    to="${1:?收件人}"; f="${2:?文件名}"; WS=$(ws_of "$to")
    [ -f "$WS/inbox/$f" ] || { echo "ERR: 无此文件"; exit 2; }
    mkdir -p "$WS/inbox/.done"
    mv "$WS/inbox/$f" "$WS/inbox/.done/"
    printf '{"ts":"%s","from":"%s","to":"%s","file":"%s","wake":"ack","unit":"-","rc":"0"}\n' \
      "$(date '+%FT%T')" "$SELF" "$to" "$f" >> "$DELIV"
    echo "ACK $f"
    ;;
  status)
    to="${1:?收件人}"; f="${2:?文件名}"; WS=$(ws_of "$to")
    if [ -f "$WS/inbox/.done/$f" ] || [ -f "$WS/inbox/.ack/$f.ack" ]; then echo "acked"
    elif [ -f "$WS/inbox/$f" ]; then
      if head -c 300 "$WS/inbox/$f" 2>/dev/null | grep -Eq 'ACK:|<!-- ACK'; then echo "acked(marker)"; else echo "pending"; fi
    else echo "missing"; fi
    ;;
  sweep)
    AGE=0; WAKE=0; MAXWAKE=48; SUPMAX=12   # 超过 48h 的只报不唤醒，避免翻旧账
    for a in "$@"; do
      case "$a" in
        --wake) WAKE=1 ;;
        --age=*) AGE="${a#--age=}" ;;
        --max-wake-age=*) MAXWAKE="${a#--max-wake-age=}" ;;
        *)
          if [ "${PREV:-}" = "--age" ]; then AGE="$a"; fi
          if [ "${PREV:-}" = "--max-wake-age" ]; then MAXWAKE="$a"; fi ;;
      esac
      PREV="$a"
    done
    SUPMAX=${MAXWAKE:-12}
    [ "$SUPMAX" -gt 12 ] && SUPMAX=12
    NOW=$(date +%s)
    python3 - "$REG" "$AGE" "$NOW" <<'PY' > /tmp/oc-sweep.txt
import json,os,sys,time
reg=json.load(open(sys.argv[1])); age=int(sys.argv[2]); now=int(sys.argv[3])
rows=[]
for a,ws in sorted(reg.items()):
    d=os.path.join(ws,'inbox')
    if not os.path.isdir(d): continue
    for f in sorted(os.listdir(d)):
        if f.startswith('.') or f.startswith('_'): continue  # '_' 开头是指令/常驻文档，不算未读消息
        p=os.path.join(d,f)
        try: st=os.stat(p)
        except OSError: continue
        mins=(now-st.st_mtime)/60.0
        try:
            head=open(p,'rb').read(300)
        except OSError:
            head=b''
        # 没权限跑 ack 的管家可以用「写回执」代替：inbox/.ack/<文件名>.ack 或文件头写 ACK:
        if os.path.exists(os.path.join(d,'.ack',f+'.ack')) or b'ACK:' in head or b'<!-- ACK' in head:
            continue
        thr=10 if b'PRIO:HIGH' in head else age   # 高优先级 10 分钟就催
        if mins>=thr: rows.append((a,f,round(mins)))
# 同一发件人给同一管家的多封未读：只唤醒最新一封，旧的常被后续结论取代（2026-12-11 模型管家反馈）
def sender(fn):
    base = fn[:-3] if fn.endswith('.md') else fn
    parts = base.split('-')
    return parts[-1] if len(parts) >= 3 else base
best = {}
for a, f, m in rows:
    k = (a, sender(f))
    if k not in best or m < best[k][1]:
        best[k] = (f, m)
for a, f, m in rows:
    flag = 'NEW' if best[(a, sender(f))][0] == f or m <= 120 else 'SUP'  # 2h 内的照常提醒，避免漏掉不同话题
    print(f"{a}\t{f}\t{m}\t{flag}")
print(f"#TOTAL {len(rows)}", file=sys.stderr)
PY
    total=$(grep -c '^' /tmp/oc-sweep.txt 2>/dev/null || echo 0)
    echo "未读（龄≥${AGE}分）：$total 条"
    cat /tmp/oc-sweep.txt
    if [ "$WAKE" = "1" ] && [ "$total" -gt 0 ]; then
      woken=0
      sort -t$'\t' -k3 -n /tmp/oc-sweep.txt -o /tmp/oc-sweep.txt 2>/dev/null || true
      while IFS=$'\t' read -r a f m fl; do
        [ -z "$a" ] && continue
        [ "$a" = "$SELF" ] && { echo "  跳过自己 $f"; continue; }
        if [ "$fl" = "SUP" ]; then echo "  跳过 $a <- $f（同发件人有更新的未读，按最新结论优先）"; continue; fi
        if [ "$woken" -ge "${WAKE_MAX:-3}" ]; then echo "  本轮唤醒已达上限 ${WAKE_MAX:-3}，其余留到下轮"; break; fi
        # 6 小时内已唤醒过同一件就不再吵（防每 15 分钟刷一遍）
        seen=$(python3 - "$DELIV" "$a" "$f" <<'PY'
import json,sys,time,os
p,a,f=sys.argv[1],sys.argv[2],sys.argv[3]
if not os.path.exists(p): print(0); raise SystemExit(0)
now=time.time()
for line in open(p, errors='ignore'):
    try: r=json.loads(line)
    except Exception: continue
    if r.get('to')==a and r.get('file')==f and r.get('wake') in ('systemd-run','sweep'):
        try:
            t=time.mktime(time.strptime(r['ts'][:19],'%Y-%m-%dT%H:%M:%S'))
        except Exception: continue
        if now-t < 6*3600: print(1); raise SystemExit(0)
print(0)
PY
)
        if [ "$seen" = "1" ]; then echo "  跳过 $a <- $f（6h 内已唤醒）"; continue; fi
        if [ "$m" -gt $((SUPMAX * 60)) ]; then echo "  跳过 $a <- $f（龄 ${m}分 > ${MAXWAKE}h，只报不唤醒）"; continue; fi
        out=$(wake "$a" "$f"); rc="${out##*:}"; unit="${out%%:*}"
        [ "$rc" = "0" ] && woken=$((woken+1))
        log_deliv x "$SELF" "$a" "$f" "sweep" "$unit" "$rc"
        echo "  唤醒 $a <- $f (龄 ${m}分) unit=$unit rc=$rc"
      done < /tmp/oc-sweep.txt
    fi
    ;;
  archive)
    DAYS=7; APPLY=0
    for a in "$@"; do case "$a" in --apply) APPLY=1 ;; --days=*) DAYS="${a#--days=}" ;; esac; done
    python3 - "$REG" "$DAYS" "$APPLY" <<'PY'
import json,os,sys,time,shutil,datetime
reg=json.load(open(sys.argv[1])); days=int(sys.argv[2]); apply_=sys.argv[3]=='1'
cut=time.time()-days*86400; tot=0; moved=0
for a,ws in sorted(reg.items()):
    d=os.path.join(ws,'inbox')
    if not os.path.isdir(d): continue
    n=0
    for f in os.listdir(d):
        if f.startswith('.'): continue
        p=os.path.join(d,f)
        if not os.path.isfile(p): continue
        tot+=1
        if os.stat(p).st_mtime >= cut: continue
        n+=1
        if apply_:
            dst=os.path.join(d,'.stale',datetime.date.today().strftime('%Y%m'))
            os.makedirs(dst,exist_ok=True)
            shutil.move(p,os.path.join(dst,f)); moved+=1
    if n: print(f"  {a:16s} 超龄 {n} 条{'（已归档）' if apply_ else '（预演）'}")
print(f"合计未读 {tot} 条，超龄(>{days}天) {moved if apply_ else '见上'}")
PY
    ;;
  health)
    python3 - "$REG" "$DELIV" <<'PY'
import json,os,sys,time,datetime
reg=json.load(open(sys.argv[1])); dl=sys.argv[2]
now=time.time(); rows=[]; hi=0; old=0; tot=0
for a,ws in reg.items():
    d=os.path.join(ws,'inbox')
    if not os.path.isdir(d): continue
    n=0; oldest=0
    for f in os.listdir(d):
        if f.startswith('.') or f.startswith('_'): continue
        p=os.path.join(d,f)
        if not os.path.isfile(p): continue
        m=(now-os.stat(p).st_mtime)/60.0; n+=1; tot+=1
        oldest=max(oldest,m)
        try: h=open(p,'rb').read(200)
        except OSError: h=b''
        if b'PRIO:HIGH' in h: hi+=1
        if m>2880: old+=1
    if n: rows.append((n,oldest,a))
rows.sort(reverse=True)
print('通道健康 %s' % datetime.datetime.now().strftime('%F %H:%M'))
print('  注册管家 %d ｜ 未读 %d 条（高优 %d，超48h %d）' % (len(reg),tot,hi,old))
for n,o,a in rows[:6]:
    print('   %-16s %3d 条  最老 %.1f 小时' % (a,n,o/60))
send=ok=fail=ack=0
if os.path.exists(dl):
    cut=now-86400
    for line in open(dl,errors='ignore'):
        try: r=json.loads(line)
        except Exception: continue
        try: t=time.mktime(time.strptime(r['ts'][:19],'%Y-%m-%dT%H:%M:%S'))
        except Exception: continue
        if t<cut: continue
        if r.get('wake')=='ack': ack+=1
        elif r.get('wake') in ('systemd-run','sweep'):
            send+=1
            if r.get('rc')=='0': ok+=1
            else: fail+=1
print('  近24h：唤醒尝试 %d（成功 %d / 失败 %d）｜ack %d' % (send,ok,fail,ack))
PY
    ;;
  broadcast)
    grp="${1:?组(all|core)}"; shift; body="$*"
    case "$grp" in
      all) LIST=$(python3 -c "import json;print(' '.join(sorted(json.load(open('$REG')))))") ;;
      core) LIST="model backup maint work hermess print" ;;
      *) LIST=$(echo "$grp" | tr ',' ' ') ;;
    esac
    n=0
    for a in $LIST; do
      [ "$a" = "$SELF" ] && continue
      bash "$0" send "$a" "$body" >/dev/null 2>&1 && n=$((n+1)) || echo "  发送失败: $a"
    done
    echo "BROADCAST $grp -> $n 个管家（各自唤醒）"
    ;;
  *)
    echo "未知指令: $cmd（whoami|send|list|read|ack|status|sweep|archive|health|broadcast）"; exit 2 ;;
esac
