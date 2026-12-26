#!/bin/bash
# backup-hash.sh —— 备份哈希清单工具（2026-10-15 主公令，分步接入：①写清单 ②删前哈希 ③周检）
#   backup-hash.sh write-latest <目录...>  # 只给各目录【最新一份】补写 .sha256（①用）
#   backup-hash.sh write <目录...>         # 给目录内所有缺清单的归档补写
#   backup-hash.sh cmp-fast <A> <B>        # 比对两副本：有清单比清单，否则按大小（②用）
#   backup-hash.sh check <目录|文件>        # 校验清单，目录模式抽样最新 1 份（③用）
set -u
VB=/home/j/.openclaw/workspace/tools/verify-backup.sh
LOG=/home/j/.openclaw/workspace/state/backup-hash.log
# 2026-12-24 哈希根治 v1.4（双审 glm+qwen4 通过后 main 合入）：9p 大文件 sha256sum/dd 空返回 → Python 64MiB 分块主算
BKLOCK=${BKLOCK:-/home/j/.openclaw/workspace/state/work/.backup.lock}
HASH_TIMEOUT=${HASH_TIMEOUT:-2400}
NAS_SHA_FILE=${NAS_SHA_FILE:-}
say() { echo "$@" | tee -a "$LOG"; }

acquire_lock() {  # 单一锁全程持有，锁不住退出（瞬时探针不算锁）
  exec 9> "$BKLOCK" || { echo "  [FAIL] 无法打开锁文件 $BKLOCK"; exit 1; }
  flock -n 9 || { echo "  skipped_lock_held lock=$BKLOCK"; exit 0; }
}
fsig() { stat -c '%s %Y' "$1" 2>/dev/null; }

hash_py_chunk() {  # $1=文件 → stdout 64hex；每 5min 心跳进 LOG；总字节对不上则失败
  timeout "$HASH_TIMEOUT" python3 - "$1" "$(stat -c %s "$1" 2>/dev/null || echo 0)" "$LOG" <<'PY'
import hashlib, os, sys, time
path, size, log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
h = hashlib.sha256(); total = 0; t0 = time.time(); last = t0
with open(path, "rb") as f:
    while True:
        b = f.read(64 * 1024 * 1024)
        if not b: break
        h.update(b); total += len(b)
        now = time.time()
        if now - last >= 300:
            mbps = total / max(now - t0, 0.001) / 1e6
            try:
                with open(log, "a") as lf:
                    lf.write("  chunk_heartbeat file=%s total=%d size=%d mbps=%.1f\n" % (os.path.basename(path), total, size, mbps))
            except Exception:
                pass
            last = now
if total != size:
    sys.exit(3)
print(h.hexdigest())
PY
}

hash_one() {  # $1=文件
  # 2026-11-07 硬修（台账 #164）：旧逻辑「.sha256 存在就直接 OK」会假绿——
  # 同名新归档、被截断的清单、手工改过的文件都算通过。改为 meta 校验：
  #   meta 存在且 size 一致 → CACHED_OK（明确标缓存命中，不算假绿）
  #   meta 缺失或 size 不一致 → 重算并重写 meta
  f="$1"; d=$(dirname "$f"); m="$f.sha256"; meta="$f.sha256.meta"
  sz=$(stat -c %s "$f" 2>/dev/null || echo 0)
  sig0=$(fsig "$f")
  if [ -f "$m" ] && [ -f "$meta" ]; then
    msz=$(grep -o '"size":[0-9]*' "$meta" 2>/dev/null | head -1 | cut -d: -f2)
    _h0=$(grep -F "$(basename "$f")" "$m" 2>/dev/null | head -1 | awk '{print $1}')
    if [ -n "$msz" ] && [ "$msz" = "$sz" ] && printf '%s' "$_h0" | grep -Eq '^[0-9a-f]{64}$'; then
      echo "  ✅ CACHED_OK $(basename "$f") size=$sz（meta 校验通过）"; return 0
    fi
    echo "  ⚠️ 缓存不可信（meta size=${msz:-无} 实际=$sz），重算: $(basename "$f")"
  elif [ -f "$m" ] && grep -q "  $(basename "$f")" "$m" && printf '%s' "$(cut -d' ' -f1 "$m" | head -1)" | grep -Eq '^[0-9a-f]{64}$'; then
    # 白名单迁移：旧清单（无 meta）由本脚本写过、文件名对得上 → 补 meta，不重算 110G（v1.4 加：必须是 64hex 才认）
    _h=$(cut -d' ' -f1 "$m" | head -1)
    printf '{"file":"%s","size":%s,"sha256":"%s","ts":"%s","migrated":true}\n' "$(basename "$f")" "$sz" "$_h" "$(date -Iseconds)" > "$meta"
    echo "  ✅ MIGRATED_OK $(basename "$f") size=$sz hash=${_h:0:12}…（旧清单补 meta，未重算）"; return 0
  elif [ -f "$m" ]; then
    echo "  ⚠️ 清单名字对不上，重算: $(basename "$f")"
  fi
  # 同尺寸同名副本已在别处算过 → 复用，118G 只算一次（2026-11-07 #164）
  for _root in /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups /mnt/x/openclaw-backups; do
    _c="$_root/$(basename "$f")"
    _csha=$(grep -o '"sha256":"[0-9a-f]*"' "$_c.sha256.meta" 2>/dev/null | head -1 | cut -d'"' -f4)
    if [ "$_c" != "$f" ] && [ -f "$_c.sha256.meta" ] && printf '%s' "$_csha" | grep -Eq '^[0-9a-f]{64}$' && [ "$(stat -c %s "$_c" 2>/dev/null || echo -1)" = "$sz" ]; then
      if cp -f "$_c.sha256" "$m" 2>/dev/null && cp -f "$_c.sha256.meta" "$meta" 2>/dev/null; then
        # 2026-12-24 v1.4：复用副本不得冒充本地校验 → source=reused-from-<盘>, verified_local=false
        case "$_root" in /mnt/d/*) _rv=D;; /mnt/e/*) _rv=E;; /mnt/h/*) _rv=H;; /mnt/x/*) _rv=X;; *) _rv="$_root";; esac
        if ! python3 - "$meta" "$_rv" <<'PY' 2>/dev/null
import json, sys
p, v = sys.argv[1], sys.argv[2]
with open(p, encoding="utf-8") as fh:
    d = json.load(fh)
d["source"] = "reused-from-" + v
d["verified_local"] = False
with open(p, "w", encoding="utf-8") as fh:
    json.dump(d, fh, ensure_ascii=False)
PY
        then echo "  [FAIL] REUSED meta rewrite failed $(basename "$f")"; rm -f "$m" "$meta"; return 1; fi
        echo "  REUSED $(basename "$f") ← $_root (source=reused-from-$_rv verified_local=false)"; return 0
      fi
    fi
  done
  # 2026-12-24 v1.4：9p 大文件 sha256sum/dd 两路都空返回（12-12、12-19 连败）→ Python 64MiB 分块主算
  H=$(hash_py_chunk "$f") || H=
  if ! printf '%s' "$H" | grep -Eq '^[0-9a-f]{64}$'; then
    echo "  [FAIL] 哈希计算失败（结果长度 ${#H}）: $(basename "$f")，不写清单"
    return 1
  fi
  sig1=$(fsig "$f")
  if [ "$sig0" != "$sig1" ]; then
    echo "  [FAIL] file_changed $(basename "$f") sig0=$sig0 sig1=$sig1，不写清单"; return 1
  fi
  if [ -f "$m" ]; then
    _he=$(cut -d' ' -f1 "$m" 2>/dev/null | head -1)
    if [ -n "$_he" ] && [ "$_he" != "$H" ]; then
      echo "  CONFLICT existing hash $(basename "$f") existing=$_he new=$H，不覆盖"; return 2
    fi
  fi
  if [ -n "$NAS_SHA_FILE" ] && [ -f "$NAS_SHA_FILE" ]; then
    _hn=$(cut -d' ' -f1 "$NAS_SHA_FILE" 2>/dev/null | head -1)
    if [ -n "$_hn" ] && [ "$_hn" != "$H" ]; then
      echo "  CONFLICT nas $(basename "$f") nas=$_hn new=$H，不写"; return 2
    fi
  fi
  printf '%s  %s\n' "$H" "$(basename "$f")" > "$m"
  printf '%s  %s\n' "$H" "$(basename "$f")" >> "$d/SHA256SUMS"
  printf '{"file":"%s","size":%s,"sha256":"%s","ts":"%s","source":"python-chunked","verified_local":true}\n' "$(basename "$f")" "$sz" "$H" "$(date -Iseconds)" > "$meta"
  echo "  ✍️ $(basename "$f")  sha256=$H size=$sz"
}

mode="${1:-}"; shift || true
case "$mode" in
  write-latest)
    acquire_lock
    for d in "$@"; do
      [ -d "$d" ] || continue
      # 2026-12-26 修：按文件名(带时间戳)取最新，不用 mtime——策略引擎 REPAIR 回捞旧档会刷新 mtime，
      # 06:00 周哈希因此误挑 12-09 的 150G 老档、耗时超时失败
      f=$(ls -1 "$d"/*.tar.gz 2>/dev/null | sort | tail -1)
      [ -n "$f" ] && hash_one "$f"
    done ;;
  write)
    acquire_lock
    for d in "$@"; do
      [ -d "$d" ] || continue
      for f in "$d"/*.tar.gz; do [ -f "$f" ] && hash_one "$f"; done
    done ;;
  cmp-strict)
    # 只认 .sha256 清单哈希；缺清单一律不通过（2026-10-16 主公令：删前必须哈希确认）
    A="${1:-}"; B="${2:-}"
    [ -f "$A" ] && [ -f "$B" ] || { echo "缺文件"; exit 2; }
    [ -f "$A.sha256" ] && [ -f "$B.sha256" ] || { echo "❌ 缺哈希清单，拒绝删除"; exit 2; }
    ha=$(cut -d' ' -f1 < "$A.sha256"); hb=$(cut -d' ' -f1 < "$B.sha256")
    if [ "$ha" = "$hb" ]; then echo "✅ 哈希一致(strict) $ha"; exit 0; else echo "❌ 哈希不一致 $ha vs $hb"; exit 2; fi ;;
  cmp-fast)
    A="${1:-}"; B="${2:-}"
    [ -f "$A" ] && [ -f "$B" ] || { echo "缺文件"; exit 1; }
    ha=""; hb=""
    [ -f "$A.sha256" ] && ha=$(cut -d' ' -f1 < "$A.sha256")
    [ -f "$B.sha256" ] && hb=$(cut -d' ' -f1 < "$B.sha256")
    if [ -n "$ha" ] && [ -n "$hb" ]; then
      if [ "$ha" = "$hb" ]; then echo "✅ 哈希一致(清单) $ha"; exit 0; else echo "❌ 哈希不一致 $ha vs $hb"; exit 2; fi
    fi
    sa=$(stat -c%s "$A" 2>/dev/null); sb=$(stat -c%s "$B" 2>/dev/null)
    if [ "$sa" = "$sb" ] && [ "${sa:-0}" -gt 0 ]; then echo "⚠️ 无清单，按大小一致($sa)"; exit 0; else echo "❌ 大小不符 $sa vs $sb"; exit 2; fi ;;
  check)
    T="${1:-}"
    [ -n "$T" ] || { echo "用法: backup-hash.sh check <目录|文件>"; exit 1; }
    if [ -d "$T" ]; then
      F=$(ls -t "$T"/*.tar.gz 2>/dev/null | head -1)
      [ -n "$F" ] || { echo "目录无归档: $T"; exit 1; }
      say "抽样校验: $(basename "$F")"
      if [ -f "$F.sha256" ]; then "$VB" check "$F"; else say "  无清单，跳过（先跑 write-latest）"; fi
    else
      [ -f "$T" ] || { echo "不存在: $T"; exit 1; }
      "$VB" check "$T"
    fi ;;
  *) sed -n '2,7p' "$0" ;;
esac
