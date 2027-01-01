#!/usr/bin/env bash
# scan-recheck.sh — 周五扫新 21:00 复查（R68）
# 用法: bash tools/scan-recheck.sh [--dry]
# 2027-01-01 改：7 天窗口外再补「今日是否真交」检查（原口径下上周记录仍在窗口内，
#   当天没交也不会被催办，例如 01-01 19:50 时 model 最新还是 12-31 却显示 OK）；--dry 只打印不催办。
set -uo pipefail
W=/home/j/.openclaw/workspace
cd "$W" || exit 1
DRY=0
for a in "$@"; do case "$a" in --dry) DRY=1 ;; esac; done
out=$(python3 tools/scan-check.py --days 7 2>&1)
miss=$(printf '%s\n' "$out" | awk '/MISS|STALE/{print $1}')
miss_today=$(python3 - <<'PY'
import json,os,datetime
reg=json.load(open('/home/j/.openclaw/state/agents-registry.json'))
today=datetime.datetime.now().strftime('%Y-%m-%d')
out=[]
for a in ['model','backup','maint','work','sheet-music','print']:
    p=os.path.join(reg.get(a,''),'state/work/scan',a+'.jsonl')
    last=None
    try:
        for l in open(p):
            l=l.strip()
            if not l: continue
            try: d=json.loads(l)
            except Exception: continue
            t=d.get('at')
            if not t: continue
            try:
                dt=datetime.datetime.fromisoformat(str(t).replace('Z','+00:00'))
                if dt.tzinfo is not None: dt=dt.astimezone()
                s=dt.strftime('%Y-%m-%d')
            except Exception:
                s=str(t)[:10]
            if last is None or s>last: last=s
    except Exception:
        out.append(a); continue
    if last != today: out.append(a)
print(' '.join(out))
PY
)
for id in $miss_today; do
  case " $miss " in *" $id "*) ;; *) miss="$miss $id" ;; esac
done
miss=$(printf '%s' "$miss" | tr -s ' ' | sed 's/^ //;s/ $//')
if [ "$DRY" = "1" ]; then
  echo "DRY miss=[$miss]"
  printf '%s\n' "$out" | tail -8
  exit 0
fi
summary=$(printf '%s\n' "$out" | tail -3 | tr '\n' ' ')
if [ -n "$miss" ]; then
  for id in $miss; do
    bash "$W/tools/agent-msg.sh" send "$id" "【扫新二次催办 · R68】21:00 复查你还没有 state/work/scan/$id.jsonl 记录（要看你自己工作区下的路径）。今天 21:30 前补一条可落地候选，写清 at/domain/candidate/source/why/test/verdict/action；仍缺就进周报点名。" >/dev/null 2>&1 || true
  done
  msg="📋 扫新复查 21:00｜待补 $(echo $miss | tr ' ' '、')｜已二次催办"
else
  msg="📋 扫新复查 21:00｜七家全部有记录 ✅"
fi
echo "$(date '+%F %T') $msg" >> "$W/state/work/scan-recheck.log"
bash "$W/tools/notify.sh" "$msg" >/dev/null 2>&1 || true
printf '%s\n' "$out" | tail -10
