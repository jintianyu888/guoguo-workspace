#!/bin/bash
# 验收 #1098 日程管家接管：迁移条数 + 提醒引擎 + 冲突检查 + 早报日程段
cd /home/j/.openclaw/workspace || { echo "ERR cd workspace"; exit 1; }
n=$(python3 tools/calctl.py list | grep -cE '复查|报税|截止')
echo "calctl_match=$n"
[ "$n" -ge 9 ] || { echo "FAIL: calctl 命中 $n < 9"; exit 3; }
systemctl --user is-active --quiet oc-calendar-remind.timer || { echo "FAIL: 提醒 timer 未活动"; exit 4; }
systemctl --user is-active --quiet oc-calendar-conflict.timer || { echo "FAIL: 冲突检查 timer 未活动"; exit 5; }
# 真跑证据：最近 24h 内至少一次实际执行
journalctl --user -u oc-calendar-remind.service --since '-24h' --no-pager 2>/dev/null | grep -q 'Finished oc-calendar-remind.service' || { echo "FAIL: 24h 内无提醒引擎执行记录"; exit 8; }
python3 tools/calendar-remind.py --now '2026-12-14 20:05' --dry-run | grep -q '日程提醒' || { echo "FAIL: d1 提醒窗口不出提醒"; exit 6; }
bash tools/morning-brief.sh | grep -q '【日程】' || { echo "FAIL: 早报无日程段"; exit 7; }
echo VERIFY_1098_OK
