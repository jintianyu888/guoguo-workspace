#!/bin/bash
# video-link-transcribe.sh — 页面里有视频但 yt-dlp 抽不到时，用无头 Chrome 抓真实媒体 URL → 下载 → 转写
# 用法: bash tools/video-link-transcribe.sh <页面URL> [--mobile] [--seconds 30] [--name 标签]
# 产出: /tmp/<标签>.mp4 /tmp/<标签>-16k.wav /tmp/<标签>.txt（转写在 systemd 单元 oc-asr-<标签> 里跑）
set -uo pipefail
W=/home/j/.openclaw/workspace
CH=$HOME/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome
PORT=9334
URL=${1:-}
[ -z "$URL" ] && { echo "用法: video-link-transcribe.sh <页面URL> [--mobile] [--seconds N] [--name 标签]"; exit 2; }
shift
MOBILE=""; SECS=30; NAME="vlink"
while [ $# -gt 0 ]; do
  case "$1" in
    --mobile) MOBILE="--mobile"; shift;;
    --seconds) SECS=$2; shift 2;;
    --name) NAME=$2; shift 2;;
    *) shift;;
  esac
done

if ! curl -s -m 3 http://127.0.0.1:$PORT/json/version >/dev/null; then
  echo "[1/4] 起无头 Chrome（端口 $PORT）"
  LD_LIBRARY_PATH=$HOME/.local/chromelibs setsid "$CH" --headless=new --no-sandbox --disable-gpu \
    --remote-debugging-port=$PORT --user-data-dir=/tmp/ocprof-vlink about:blank </dev/null >/tmp/chrome-$PORT.log 2>&1 &
  for i in $(seq 1 15); do sleep 1; curl -s -m 2 http://127.0.0.1:$PORT/json/version >/dev/null && break; done
fi

echo "[2/4] 抓媒体 URL（$SECS 秒）"
MEDIA=$(timeout $((SECS+40)) node "$W/tools/netcap.mjs" "$URL" "$SECS" $MOBILE 2>/dev/null | grep -i -E '\.mp4|mime.*video|m3u8' | head -1 | cut -f1)
[ -z "$MEDIA" ] && { echo "FAIL: 没抓到媒体 URL（页面可能要登录/验证码）"; exit 1; }
echo "  media: ${MEDIA:0:120}..."

echo "[3/4] 下载"
curl -sS -A 'Mozilla/5.0' -m 900 "$MEDIA" -o "/tmp/$NAME.mp4" -w "  http=%{http_code} size=%{size_download}\n" || { echo "FAIL: 下载失败"; exit 1; }
[ -s "/tmp/$NAME.mp4" ] || { echo "FAIL: 文件为空"; exit 1; }
"$HOME/.local/bin/ffmpeg" -y -i "/tmp/$NAME.mp4" -ar 16000 -ac 1 "/tmp/$NAME-16k.wav" -loglevel error || { echo "FAIL: 抽音失败"; exit 1; }

echo "[4/4] 转写（systemd 单元 oc-asr-$NAME，CPU small 约 1.5-2 倍音频时长）"
cat > /tmp/asr-$NAME.py <<'PY'
import sys
from faster_whisper import WhisperModel
m = WhisperModel('small', device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)
segs, info = m.transcribe(sys.argv[1], language='zh', vad_filter=True, beam_size=1)
out = [f"[{int(s.start//60):02d}:{int(s.start%60):02d}] {s.text.strip()}" for s in segs]
open(sys.argv[2], 'w', encoding='utf-8').write("\n".join(out))
print("SEGMENTS", len(out))
PY
systemctl --user reset-failed oc-asr-$NAME 2>/dev/null
if systemd-run --user --unit=oc-asr-$NAME --collect timeout 3600 "$W/tools/asr-venv/bin/python3" "/tmp/asr-$NAME.py" "/tmp/$NAME-16k.wav" "/tmp/$NAME.txt" >/dev/null 2>&1; then
  echo "OK 转写已在后台跑：systemctl --user status oc-asr-$NAME；完成后读 /tmp/$NAME.txt"
else
  echo "FAIL: systemd-run 派发失败"; exit 1
fi
