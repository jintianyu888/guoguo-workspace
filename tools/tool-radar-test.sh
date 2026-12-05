#!/usr/bin/env bash
# tool-radar-test.sh v2 — 隔离试装/探测候选工具（零 token，不污染系统）
# 用法: bash tools/tool-radar-test.sh <git-url|local-path> [slug]
# 取源码走 codeload tarball + 代理（git clone 在本机 TLS 握手失败）
set -u
WS="$(cd "$(dirname "$0")/.." && pwd)"
URL="${1:?用法: tool-radar-test.sh <git-url> [slug]}"
SLUG="${2:-$(basename "${URL%.git}" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9._-')}"
OUT="$WS/state/tool-radar/tests"; mkdir -p "$OUT"
REP="$OUT/$SLUG.md"; T="$REP.tmp"
TMP="$(mktemp -d /tmp/radar-XXXXXX)"; trap 'rm -rf "$TMP"' EXIT
export https_proxy="${https_proxy:-http://172.18.240.1:7891}" http_proxy="${http_proxy:-http://172.18.240.1:7891}"
: > "$T"
log(){ echo "$*" >> "$T"; }
log "# 试装探测：$SLUG"
log "- 来源：$URL"
log "- 时间：$(date '+%F %T')"
S=""
if [ -d "$URL" ]; then cp -r "$URL" "$TMP/src"; S="$TMP/src"
else
  OWNER_REPO=$(echo "$URL" | sed -E 's#https?://github.com/##; s#\.git$##; s#/$##')
  BR=$(curl -s --max-time 20 "https://api.github.com/repos/$OWNER_REPO" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("default_branch","main"))' 2>/dev/null)
  [ -z "${BR:-}" ] && BR=main
  log "- 分支：$BR"
  if curl -sL --max-time 240 -o "$TMP/src.tgz" "https://codeload.github.com/$OWNER_REPO/tar.gz/refs/heads/$BR" && [ -s "$TMP/src.tgz" ]; then
    mkdir -p "$TMP/x" && tar xzf "$TMP/src.tgz" -C "$TMP/x" 2>>"$T" && S=$(find "$TMP/x" -maxdepth 1 -mindepth 1 -type d | head -1)
    log "- 源码：tarball $(du -h "$TMP/src.tgz" | cut -f1)"
  else
    log "- 取源码失败（tarball 下载异常）"; cat "$T" > "$REP"; rm -f "$T"; echo "FAIL $REP"; exit 1
  fi
fi
log "- 体积：$(du -sh "$S" | cut -f1)  文件数：$(find "$S" -type f | wc -l)"
log "- 许可证：$(ls "$S" | grep -iE '^(license|copying)' | head -1 || echo 未找到)"
log "- Python 文件：$(find "$S" -type f -name '*.py' | wc -l) ｜ C/C++：$(find "$S" -type f \( -name '*.c' -o -name '*.cc' -o -name '*.cpp' -o -name '*.h' \) | wc -l)"
if [ -f "$S/pyproject.toml" ] || [ -f "$S/setup.py" ]; then
  log "- 类型：Python 包"
  python3 -m venv "$TMP/venv" >/dev/null 2>&1
  if timeout 300 "$TMP/venv/bin/pip" install -q "$S" >>"$T" 2>&1; then log "    安装: OK"; else log "    安装: FAIL"; fi
elif [ -f "$S/package.json" ]; then
  log "- 类型：Node 包"
  if ( cd "$S" && timeout 300 npm install --no-audit --no-fund --silent >>"$T" 2>&1 ); then log "    安装: OK"; else log "    安装: FAIL"; fi
elif [ -f "$S/CMakeLists.txt" ] || [ -f "$S/Makefile" ]; then
  log "- 类型：C/C++ 构建项目（不自动编译，需人工评估依赖）"
elif [ -f "$S/Cargo.toml" ]; then
  log "- 类型：Rust（不自动编译）"
elif [ -f "$S/go.mod" ]; then
  log "- 类型：Go（不自动编译）"
else
  log "- 类型：未识别（脚本/二进制集合）"
fi
log "- 顶层条目：$(ls -1 "$S" | head -12 | tr '\n' ' ')"
if grep -q '安装: OK' "$T" 2>/dev/null; then
  log "- 初判：✅ 沙箱可装，值得进实测（性能/体积/依赖）"
else
  log "- 初判：⚠️ 未自动装通或非包管理项目，读 README 人工判断"
fi
{ echo; echo '~~~'; tail -40 "$T"; echo '~~~'; } >> "$REP"
rm -f "$T"
echo "REPORT $REP"
