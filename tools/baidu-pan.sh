#!/usr/bin/env bash
# 百度网盘 CLI 包装（BaiduPCS-Go）
set -euo pipefail
BIN=/home/j/.openclaw/tools/baidupan/BaiduPCS-Go-v4.0.2-linux-amd64/BaiduPCS-Go
cmd="${1:-help}"; shift || true
case "$cmd" in
  ls)      exec "$BIN" ls "${1:-/}" ;;
  up)      exec "$BIN" upload "$1" "${2:-/}" ;;
  down)    exec "$BIN" download "$1" --saveto "${2:-/home/j/.openclaw/tmp}" ;;
  quota)   exec "$BIN" quota ;;
  who)     exec "$BIN" who ;;
  mkdir)   exec "$BIN" mkdir "$1" ;;
  rm)      exec "$BIN" rm "$1" ;;
  *) echo "用法: baidu-pan.sh ls|up|down|quota|who|mkdir|rm ..."; exit 1 ;;
esac
