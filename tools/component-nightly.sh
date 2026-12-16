#!/bin/bash
# component-nightly.sh v1.0 (2026-12-12) —— 自用组件每日检测 + 低风险自动升级
# 覆盖：npm 全局补丁级（含回滚）、yt-dlp（含备份回滚）；apt/本体/ollama/venv 只检测并报缺口
set -u
export PATH=/home/j/.npm-global/bin:/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
W=/home/j/.openclaw/workspace
cd "$W" || exit 3
LOG=$W/state/work/component-nightly.log
J=$W/state/work/component-status.json
say(){ printf '%s %s\n' "$(date '+%F %H:%M:%S')" "$*" | tee -a "$LOG"; }
notify(){ NOTIFY_IMPORTANT=1 timeout 60 bash "$W/tools/notify.sh" "$1" >/dev/null 2>&1 || true; }

say "===== 组件检测/升级开始 ====="
timeout 900 python3 "$W/tools/component-status.py" --apply >/dev/null 2>&1
RC=$?
say "检测结束 rc=$RC"
[ -f "$J" ] || { say "✗ 没有产出 $J"; notify "【组件】检测脚本没产出结果，需人工看 $LOG"; exit 1; }

SUM=$(python3 - "$J" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
a=d.get("applied",{}) or {}
npm=[x for x in (a.get("npm") or []) if x.get("ok")]
npmf=[x for x in (a.get("npm") or []) if not x.get("ok")]
rb=a.get("npm_rollback") or []
y=a.get("ytdlp") or None
parts=[]
if npm: parts.append("npm 升级 %d 个：" % len(npm) + ", ".join("%s→%s" % (x["name"].split("/")[-1], x["to"]) for x in npm[:5]))
if npmf: parts.append("npm 失败 %d 个" % len(npmf))
if rb: parts.append("已回滚 " + ", ".join(x["name"] for x in rb))
if y: parts.append("yt-dlp " + ("升级成功 " + (y.get("current") or "") if y.get("ok") else "失败已回滚"))
ap=d.get("apt",{})
if ap.get("security"): parts.append("apt 安全更新待装 %d 个（需 sudo）" % len(ap["security"]))
elif ap.get("upgradable"): parts.append("apt 普通更新 %d 个" % ap["upgradable"])
print("；".join(parts))
PY
)
say "摘要：$SUM"
if [ -n "$SUM" ]; then notify "【组件升级】$SUM（详见 state/work/component-status.md）"; fi
# 升级报告（每次升级后必出，含变化清单与合格判定）
timeout 180 python3 "$W/tools/upgrade-report.py" --push >> "$LOG" 2>&1 || say "⚠ 升级报告生成失败"
say "===== 结束 ====="
exit 0

