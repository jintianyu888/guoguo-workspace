#!/bin/bash
# 0点后按主公令关掉今晚看的程序（2026-12-12 23:54 令）
W=/home/j/.openclaw/workspace
LOG=$W/state/work/night-stop-viewing.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }
say "开始"
# 1) 摄像头流 8099
systemctl --user stop maker-cam-live.service && say "maker-cam-live 已停(8099 代理失效)" || say "maker-cam-live 停止失败"
# 2) 灶谱网页 18893
systemctl --user stop oc-caipu.service && say "oc-caipu 已停(18893)" || say "oc-caipu 停止失败"
sleep 2
ss -ltn 2>/dev/null | grep -qE ':(8099|18893)\b' && say "警告：仍有端口在听" || say "端口 8099/18893 已无监听"
say "完成"
