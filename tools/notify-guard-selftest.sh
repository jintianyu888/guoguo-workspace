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

echo "RESULT pass=$PASS fail=$FAIL"
[ "$FAIL" = "0" ]
