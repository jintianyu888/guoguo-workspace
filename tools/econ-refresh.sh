#!/bin/bash
# econ-refresh.sh v1.0 (2026-12-03) —— 模型经济 econ.json 定时刷新（零 token）
# 批准：干活管家 2026-12-03（每 4h + 开机 5 分钟；单次失败只记日志，连续 2 次失败才进告警总线）
set -uo pipefail
WS=/home/j/.openclaw/workspace
LOG=$WS/state/model-econ/refresh.log
ST=$WS/state/model-econ/refresh.state.json
mkdir -p "$(dirname "$LOG")"
ts(){ date '+%F %T'; }
out=$(cd "$WS" && timeout 180 python3 tools/model-ops.py refresh 2>&1); rc=$?
printf '%s rc=%s %s\n' "$(ts)" "$rc" "$(printf '%s' "$out" | tail -2 | tr '\n' ' ')" >> "$LOG"
# 连续失败计数
python3 - "$ST" "$rc" "$out" "$LOG" <<'PY'
import json,os,sys,datetime
st_p,rc,out,log=sys.argv[1],int(sys.argv[2]),sys.argv[3],sys.argv[4]
try: st=json.load(open(st_p))
except Exception: st={"fails":0}
ok = (rc==0 and 'econ.json 已更新' in out)
if ok: st={"fails":0}
else:
    st["fails"]=int(st.get("fails",0))+1
    st["last_err"]=(out.strip().splitlines()[-1] if out.strip() else "rc=%d"%rc)[:300]
    st["last_at"]=datetime.datetime.now().isoformat(timespec="seconds")
json.dump(st,open(st_p,'w'),ensure_ascii=False)
if st["fails"]==2:
    line={"ts":datetime.datetime.now().isoformat(timespec="seconds"),"level":"P1",
          "src":"econ-refresh","text":"模型经济刷新连续 2 次失败：%s（日志 %s）"%(st.get("last_err",""),log)}
    os.makedirs(os.path.dirname(log)+"/../alerts",exist_ok=True)
    with open('/home/j/.openclaw/workspace/state/alerts/alerts.jsonl','a') as f:
        f.write(json.dumps(line,ensure_ascii=False)+'\n')
    print("ALERT 已写告警总线（连续 2 次失败）")
print("fails=%d"%st["fails"])
PY
exit 0
