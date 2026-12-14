#!/usr/bin/env bash
# pkg-smoke.sh v1.1 (2026-12-15) —— 升级后的分层冒烟：导入 -> 底层能力 -> 真实动作
# v1.1 2026-12-15: 补 ~/.local/bin 进 PATH（夜间 cron/systemd 环境无该目录，fw-decode 裸调 ffmpeg 误杀 FileNotFoundError）
# 用法: pkg-smoke.sh asr|embed
# 退出码: 0 通过 / 3 失败 / 4 路径不可用
set -uo pipefail
W=/home/j/.openclaw/workspace
export PATH="${HOME:-/home/j}/.local/bin:$PATH"
if [ $# -lt 1 ]; then echo "用法: pkg-smoke.sh asr|embed" >&2; exit 4; fi
V=$1
case "$V" in
  asr)   VENV=$W/tools/asr-venv ;;
  embed) VENV=$W/tools/embed-venv ;;
  *) echo "用法: pkg-smoke.sh asr|embed" >&2; exit 4 ;;
esac
[ -x "$VENV/bin/python" ] || { echo "SMOKE_FAIL|venv 不存在 $VENV"; exit 4; }
PY=$VENV/bin/python

pass=0; fail=0
chk() {
  local label="$1" code="$2" out
  if out=$(timeout 90 "$PY" -c "$code" 2>&1); then
    echo "SMOKE_OK|$label|$(printf '%s' "$out" | tr '\n' ' ')"
    pass=$((pass+1))
  else
    echo "SMOKE_FAIL|$label|$(printf '%s' "$out" | tr '\n' ' ')"
    fail=$((fail+1))
  fi
}

if [ "$V" = "asr" ]; then
  chk "import" "import av, ctranslate2, faster_whisper, yt_dlp, huggingface_hub, zstandard, pypdfium2; print('ok')"
  # 2026-12-13：av 大版本会改 av.open() 参数，仅 import 查不出来；这里真解码一段
  chk "fw-decode" "import subprocess,tempfile,os; p=tempfile.mktemp(suffix='.wav'); subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-ar','16000','-ac','1',p],check=True); from faster_whisper.audio import decode_audio; a=decode_audio(p); print('samples',len(a)); os.remove(p)"
  chk "av-codec" "import av; print(len(av.codecs_available))"
  chk "ct2-cpu" "import ctranslate2; print(','.join(sorted(ctranslate2.get_supported_compute_types('cpu'))))"
  chk "ytdlp" "import yt_dlp; print(yt_dlp.version.__version__)"
else
  chk "import" "import fastembed, onnxruntime, httpx, huggingface_hub; print('ok')"
  chk "ort-providers" "import onnxruntime as o; print(','.join(o.get_available_providers()))"
  chk "ort-device" "import onnxruntime as o; print(o.get_device())"
  chk "fastembed-catalog" "from fastembed import TextEmbedding; print(len(TextEmbedding.list_supported_models()))"
fi

echo "SMOKE_SUMMARY|$V|pass=$pass|fail=$fail"
[ "$fail" -eq 0 ] && exit 0 || exit 3
