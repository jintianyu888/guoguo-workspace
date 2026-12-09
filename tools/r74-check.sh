#!/usr/bin/env bash
# r74-check.sh —— R74 推送说人话：自动推送必须①写清发生了什么②不出现内部黑话尾巴③不推纯"已解除"
set -u
W=/home/j/.openclaw/workspace
fail=0
grep -q '看得懂版' "$W/tools/alert-digest.py" || { echo 'FAIL alert-digest 未使用人话标题'; fail=1; }
grep -q '恢复：%d 项（已静默' "$W/tools/cron-failure-alert.py" || { echo 'FAIL cron-failure-alert 仍在推"已解除"'; fail=1; }
grep -q '归属：未标注' "$W/tools/alert-digest.py" && { echo 'FAIL digest 仍会带出处尾巴'; fail=1; }
grep -q '系统自检（openclaw doctor）' "$W/tools/doctor-daily.sh" || { echo 'FAIL doctor 日报仍是生数据'; fail=1; }
[ "$fail" = 0 ] && echo 'R74_OK 推送文案符合说人话要求'
exit $fail
