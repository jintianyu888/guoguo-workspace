#!/bin/bash
# model-slot.sh —— 按时段切换主力模型
# 2026-10-19 主公令：工作日高峰档（09-12，DeepSeek 全价）走 GLM 省真金白银；
# 半价档（午间12-14、18点后夜间、周末节假日全天）走 deepseek-flash——半价便宜，且不烧 GLM 积分
# 2026-11-24 更新：Kimi 已退役（额度耗尽+403），下午档改走 zai/glm-5.4；全链路不再引用 kimi/minimax/qwen
# 用法: model-slot.sh peak|afternoon|offpeak
set -u
W=/home/j/.openclaw/workspace
LOG=$W/state/work/model-slot.log
mkdir -p "$W/state/work"
GLM='{"primary":"zai/glm-5.3-flash","fallbacks":["zai/glm-5.4","deepseek/deepseek-flash","ollama/gpt-oss:20b"]}'
ZAI='{"primary":"zai/glm-5.4","fallbacks":["zai/glm-5.3-flash","deepseek/deepseek-flash","ollama/gpt-oss:20b"]}'
DS='{"primary":"deepseek/deepseek-flash","fallbacks":["zai/glm-5.3-flash","ollama/gpt-oss:20b"]}'
case "${1:-}" in
  peak)           JSON="$GLM" ;;   # 上午高峰全价档：GLM 主力
  afternoon)      JSON="$GLM" ;;  # 下午档：GLM 主力（避开编码卡 ToS），Kimi 仅在 fallback 链
  offpeak)        JSON="$DS" ;;    # 半价档：DeepSeek 主力
  *) echo "用法: $0 peak|afternoon|offpeak" >&2; exit 2;;
esac
if openclaw config set agents.defaults.model --strict-json "$JSON" >>"$LOG" 2>&1; then
  echo "== $(date '+%F %T') 切到 $1 ==" >> "$LOG"
  # 2026-12-21 R81：配置改动后 30 分钟内必须留回归记录（模型链切换=链条变更）
  timeout 300 python3 "$W/tools/post-upgrade-regression.py" --scope core >>"$LOG" 2>&1 || true
else
  echo "== $(date '+%F %T') 切换失败 ($1) ==" >> "$LOG"; exit 1
fi
