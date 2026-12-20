#!/bin/bash
set -u
G="python3 /home/j/.openclaw/workspace/tools/notify-guard.py"
T=/tmp/ngv2-test
PASS=0; FAIL=0
ck(){ if [ "$2" = "$3" ]; then echo "PASS $1"; PASS=$((PASS+1)); else echo "FAIL $1: got [$2] want [$3]"; FAIL=$((FAIL+1)); fi; }
reset(){ rm -rf "$T"; mkdir -p "$T"; export NOTIFY_GUARD_DIR="$T"; }
first(){ printf '%s\n' "$1" | head -n1; }

# T1 跨脚本不互杀（3 个不同 sys 脚本各 1 条 → 全 allow）
reset
o1=$(first "$($G --agent unknown --script upgrade-report.py --text '升级A' 2>/dev/null)")
o2=$(first "$($G --agent unknown --script cron-digest.py --text '摘要B' 2>/dev/null)")
o3=$(first "$($G --agent unknown --script notify-flush.sh --text '补发C' 2>/dev/null)")
ck "T1a" "$o1" "allow"; ck "T1b" "$o2" "allow"; ck "T1c" "$o3" "allow"
ck "T1-bucket" "$($G --agent unknown --script upgrade-report.py --text '探测桶' | sed -n 's/^BUCKET=//p')" "sys:upgrade-report.py"

# T2 同脚本 3 条 → 第3条 mute；第4条 normal 被吞但进 deferred
reset
a1=$(first "$($G --agent unknown --script spam.sh --text '甲条' 2>/dev/null)")
a2=$(first "$($G --agent unknown --script spam.sh --text '乙条' 2>/dev/null)")
a3=$(first "$($G --agent unknown --script spam.sh --text '丙条触发' 2>/dev/null)")
ck "T2a" "$a1" "allow"; ck "T2b" "$a2" "allow"; ck "T2c" "$a3" "mute"
a4=$(first "$($G --agent unknown --script spam.sh --text '丁条被吞全文XYZ' 2>/dev/null)")
ck "T2d" "$a4" "mute"
ck "T2-deferred" "$(grep -c '丁条被吞全文XYZ' $T/deferred.jsonl 2>/dev/null)" "1"

# T3 静音中 important 照常放行（升级报告不被吞）
i1=$(first "$($G --agent unknown --script upgrade-report.py --level important --text '【升级报告 2026-12-16】批次 3' 2>/dev/null)")
ck "T3a-important-allow" "$i1" "allow"
# 再让升级报告独占无静音时，发两次同文 → 第2次 dedup；数字变了 → 放行
reset
$G --agent unknown --script upgrade-report.py --level important --text '【升级报告 2026-12-16】批次 3 合格 3' >/dev/null
o=$(first "$($G --agent unknown --script upgrade-report.py --level important --text '【升级报告 2026-12-16】批次 3 合格 3' 2>/dev/null)")
ck "T3b-dedup-same" "$o" "dedup"
o=$(first "$($G --agent unknown --script upgrade-report.py --level important --text '【升级报告 2026-12-16】批次 4 合格 4' 2>/dev/null)")
ck "T3c-newnumbers-pass" "$o" "allow"

# T4 alert 永远放行（即使桶已静音）并能在 CLI --alert 下被识别（走 notify.sh 断言见 T6）
reset
$G --agent maint --text x >/dev/null; $G --agent maint --text y >/dev/null; $G --agent maint --text z >/dev/null
o=$(first "$($G --agent maint --level alert --text '告警X' 2>/dev/null)")
ck "T4-alert-pass" "$o" "allow"

# T5 积压补发：造一条 11 分钟前的 deferred → --flush-due 输出摘要且只推进游标
reset
python3 - "$T/deferred.jsonl" <<'PY'
import json,sys,time
rec={"at":time.time()-700,"ts":"x","bucket":"sys:spam.sh","level":"normal","reason":"mute","text":"一条被吞的重要摘要AAAA"}
open(sys.argv[1],"a",encoding="utf-8").write(json.dumps(rec,ensure_ascii=False)+"\n")
PY
f=$($G --flush-due --limit 3)
ck "T5a-flush-has" "$(printf '%s' "$f" | grep -c '被吞的重要摘要AAAA')" "1"
f2=$($G --flush-due --limit 3)
ck "T5b-flush-once" "$(printf '%s' "$f2" | grep -c 'AAAA')" "0"

# T6 notify.sh 端到端（dry）：CLI --alert 被闸门当 alert；NOTIFY_IMPORTANT=1 走 important 桶
reset
out=$(NOTIFY_GUARD_DIR=$T NOTIFY_DRY=1 bash /home/j/.openclaw/workspace/tools/notify.sh --alert "测试CLI告警" 2>/dev/null)
ck "T6a-dry-output" "$(printf '%s' "$out" | grep -c '测试CLI告警')" "1"
ck "T6b-alert-level" "$(python3 - "$T/bursts.jsonl" <<'PY'
import json,os,sys
# alert 在无刷屏时不写 bursts；改查 guard.json events 第3元素
d=json.load(open(os.path.join(os.environ['NOTIFY_GUARD_DIR'],'guard.json')))
ev=[e for v in d['agents'].values() for e in v.get('events',[])]
print('alert' if any(len(e)>2 and e[2]=='alert' for e in ev) else 'no')
PY
)" "alert"
out2=$(NOTIFY_GUARD_DIR=$T NOTIFY_DRY=1 NOTIFY_IMPORTANT=1 NOTIFY_AGENT=upgrade-report bash /home/j/.openclaw/workspace/tools/notify.sh "【升级报告】测试" 2>/dev/null)
ck "T6c-important-bucket" "$(python3 - "$T/guard.json" <<'PY'
import json,os,sys
d=json.load(open(os.path.join(os.environ['NOTIFY_GUARD_DIR'],'guard.json')))
print('yes' if 'upgrade-report' in d['agents'] else 'no')
PY
)" "yes"


# T7 2026-12-17：日程管家消息按来源自动 important（静音中也放行；普通文本含关键词不升级）
reset
python3 - "$T/guard.json" <<'PY'
import json,sys,time
json.dump({"agents":{"calendar":{"events":[],"muted_until":time.time()+3600,"day":time.strftime("%Y-%m-%d"),"day_count":30,"suppressed":0}}},open(sys.argv[1],"w"))
PY
o=$(first "$($G --agent calendar --text '日程提醒：09:00 美签面签资料' 2>/dev/null)")
ck "T7a-calendar-auto-important" "$o" "allow"
ck "T7b-calendar-level" "$(python3 - "$T/guard.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1])); ev=d['agents']['calendar']['events']
print(ev[-1][2] if ev and len(ev[-1])>2 else 'no')
PY
)" "important"
n8=0
for i in 1 2 3 4 5 6 7 8; do
  r=$(first "$($G --agent calendar --text "日程提醒第${i}条：事项${i}" 2>/dev/null)")
  [ "$r" = "allow" ] && n8=$((n8+1))
done
ck "T7c-8-important-all-allow" "$n8" "8"
o=$(first "$($G --agent main --text '普通通知里提一句 日程提醒 不该升级' 2>/dev/null)")
ck "T7d-no-text-upgrade-allow" "$o" "allow"
ck "T7e-main-still-normal" "$(python3 - "$T/guard.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1])); ev=d['agents']['main']['events']
print(ev[-1][2] if ev and len(ev[-1])>2 else 'no')
PY
)" "normal"

# T8 2026-12-17：静默窗队列聚合补发（普通 5 条→1 条摘要，dry 不删队列）
reset
TQ="$T/q"; mkdir -p "$TQ"
for i in 1 2 3 4 5; do
  python3 - "$TQ/20261217-04000$i.json" "$i" <<'PY'
import json,sys
f,i=sys.argv[1],sys.argv[2]
json.dump({"ts":"2026-12-17T04:00:0"+i,"alert":0,"target":"user:testtarget","message":"队列消息 "+i+" 号","agent":"main","account":"maint"},open(f,"w",encoding="utf-8"),ensure_ascii=False)
PY
done
out=$(NOTIFY_QUEUE_DIR="$TQ" NOTIFY_GUARD_DIR="$T" bash /home/j/.openclaw/workspace/tools/notify-flush.sh --dry-run 2>&1)
ck "T8a-one-digest" "$(printf '%s' "$out" | grep -c '静默窗补发')" "1"
ck "T8b-all5-in-digest" "$(printf '%s' "$out" | grep -o '队列消息' | wc -l)" "5"
ck "T8c-dry-keeps-queue" "$(ls "$TQ"/*.json 2>/dev/null | wc -l)" "5"

# T9 2026-12-20：digest 级不占刷屏额度、不与 normal 共享去重、静音中可放行
reset
d1=$(first "$($G --agent main --script node-watch.sh --level digest --text 'digest 甲' 2>/dev/null)")
d2=$(first "$($G --agent main --script node-watch.sh --level digest --text 'digest 乙' 2>/dev/null)")
d3=$(first "$($G --agent main --script node-watch.sh --level digest --text 'digest 丙' 2>/dev/null)")
d4=$(first "$($G --agent main --level normal --text '重启回执' 2>/dev/null)")
ck "T9a" "$d1" "allow"; ck "T9b" "$d2" "allow"; ck "T9c" "$d3" "allow"; ck "T9d-normal-after-digest" "$d4" "allow"
reset
x1=$(first "$($G --agent main --level digest --text '同一句' 2>/dev/null)")
x2=$(first "$($G --agent main --level normal --text '同一句' 2>/dev/null)")
ck "T9e-digest-then-normal" "$x1/$x2" "allow/allow"
reset
for w in 一 二 三 四; do $G --agent main --level normal --text "刷屏 $w" >/dev/null 2>&1; done
m1=$(first "$($G --agent main --level digest --text '静音中 digest' 2>/dev/null)")
ck "T9f-digest-while-muted" "$m1" "allow"

 echo "RESULT pass=$PASS fail=$FAIL"
[ "$FAIL" = "0" ]
