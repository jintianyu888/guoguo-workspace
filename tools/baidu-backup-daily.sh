#!/usr/bin/env bash
# baidu-backup-daily.sh v1.0 (2026-12-10)
# A 机「核心代码+账本」加密上传百度网盘 /guoguo-backup/daily/，保留 7 天。
# 只打白名单（代码/账本/文档），不打二进制、venv、缓存、日志、媒体。
# 用法: bash tools/baidu-backup-daily.sh [--dry] [--verify] [--keep N]
set -uo pipefail
umask 077

W=/home/j/.openclaw/workspace
BIN=/home/j/.openclaw/tools/baidupan/BaiduPCS-Go-v4.0.2-linux-amd64/BaiduPCS-Go
REMOTE=/guoguo-backup/daily
ESCROW=/home/j/.cloud-escrow
PWFILE=$ESCROW/guoguo-core.pw
STAGE=/home/j/.openclaw/tmp/baidu-backup-stage
LED=$W/state/backup/baidu-ledger.jsonl
LOG=$W/state/work/baidu-backup.log
LOCK=$W/state/work/baidu-backup.lock
MAX_BYTES=$((4*1024*1024*1024))
MIN_FREE_GB=50
KEEP=7
DRY=0; VERIFY=0

while [ $# -gt 0 ]; do case "$1" in
  --dry) DRY=1;;
  --verify) VERIFY=1;;
  --keep) KEEP="${2:-7}"; shift;;
  *) echo "未知参数: $1"; exit 2;;
esac; shift; done

mkdir -p "$STAGE" "$ESCROW" "$(dirname "$LED")" "$(dirname "$LOG")"
chmod 700 "$ESCROW"
exec 9>"$LOCK"
flock -n 9 || { echo "SKIP 已有实例在跑"; exit 0; }

if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 5242880 ]; then
  tail -n 2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
alert(){ bash "$W/tools/notify.sh" --alert "$1" >/dev/null 2>&1 || true; }
cleanup(){ rm -rf "$STAGE" 2>/dev/null || true; }
die(){ log "❌ $*"; alert "❌ 百度网盘备份失败：$*"; cleanup; exit 1; }

STAMP=$(date +%Y%m%d)
PKG="guoguo-core-$STAMP.tar.gz"
ENC="$PKG.enc"

# ---------- 1. 闸：网盘剩余空间 ----------
free_gb=$(bash "$W/tools/baidu-pan.sh" quota 2>/dev/null | python3 -c '
import sys,re
t=0.0; u=0.0
for m in re.finditer(r"(总空间|已用空间):\s*([\d.]+)\s*([TGM]B)", sys.stdin.read()):
    v=float(m.group(2)); k=m.group(3); v*={"TB":1024,"GB":1,"MB":1/1024}[k]
    if m.group(1)=="总空间": t=v
    else: u=v
print(int(t-u))
' 2>/dev/null)
[ -z "${free_gb:-}" ] && die "取不到网盘配额"
log "网盘剩余 ${free_gb}GB（闸 ${MIN_FREE_GB}GB）"
[ "$free_gb" -lt "$MIN_FREE_GB" ] && die "网盘剩余 ${free_gb}GB < ${MIN_FREE_GB}GB，中止"

# ---------- 2. 白名单文件清单 ----------
LIST=$STAGE/filelist.txt
DBLIST=$STAGE/dblist.txt
SKIPLIST=$STAGE/skipped-big.txt
: > "$LIST"; : > "$DBLIST"; : > "$SKIPLIST"
cd "$W" || die "进不去 $W"

add_tools(){
  find tools \( -name '*-venv' -o -path tools/lo -o -path tools/py-tts -o -name venv -o -name node_modules -o -name __pycache__ -o -name models -o -name '*.egg-info' -o -name .history -o -name .git \) -prune -o \
    -type f \( -name '*.py' -o -name '*.sh' -o -name '*.ps1' -o -name '*.md' -o -name '*.json' -o -name '*.txt' \) -size -5M -print 2>/dev/null
}
add_all(){
  find "$1" \( -name '*-venv' -o -name venv -o -name node_modules -o -name __pycache__ -o -name models -o -name .history -o -name .git \) -prune -o \
    -type f ! -name '*.log' ! -name '*.mp4' ! -name '*.wav' ! -name '*.mp3' ! -name '*.zst' ! -path '*main-sessions*' -size -"$2" -print 2>/dev/null
}
add_tools >> "$LIST"
add_all docs 20M >> "$LIST"
add_all panel 20M >> "$LIST"
for f in AGENTS.md USER.md MEMORY.md SOUL.md IDENTITY.md TOOLS.md README.md package.json openclaw.json .gitignore; do
  [ -f "$f" ] && [ "$(stat -c %s "$f")" -lt 5242880 ] && echo "$f" >> "$LIST"
done
for d in state/tasks state/ledger state/skills state/apps state/model state/alert state/backup; do
  [ -d "$d" ] && add_all "$d" 20M >> "$LIST"
done
find state -maxdepth 1 -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.json' -o -name '*.jsonl' \) -size -20M -print 2>/dev/null >> "$LIST"

: > "$LIST.clean"
while IFS= read -r f; do
  [ -f "$f" ] || continue
  sz=$(stat -c %s "$f" 2>/dev/null || echo 0)
  if [ "$sz" -gt $((20*1024*1024)) ]; then echo "$sz $f" >> "$SKIPLIST"; else echo "$f" >> "$LIST.clean"; fi
done < "$LIST"
sort -u "$LIST.clean" > "$LIST"

DBROOT=$STAGE/dbroot
rm -rf "$DBROOT"; mkdir -p "$DBROOT"
while IFS= read -r f; do
  case "$f" in *.db|*.db-wal|*.db-shm) ;; *) continue;; esac
  mkdir -p "$DBROOT/$(dirname "$f")"
  cp -p "$f" "$DBROOT/$f" 2>/dev/null || true
  echo "$f" >> "$DBLIST"
done < "$LIST"
grep -vE '\.db(-wal|-shm)?$' "$LIST" > "$LIST.nodb" && mv "$LIST.nodb" "$LIST"

# 网关配置整体进加密包（不单独明文上传）
EXTRA=$STAGE/extra; mkdir -p "$EXTRA"
if [ -f /home/j/.openclaw/openclaw.json ]; then
  cp -p /home/j/.openclaw/openclaw.json "$EXTRA/openclaw.json"
  echo "openclaw.json" >> "$DBLIST"
fi

NF=$(wc -l < "$LIST"); ND=$(wc -l < "$DBLIST"); BIG=$(wc -l < "$SKIPLIST")
log "白名单：$NF 个文件 + $ND 个 db（跳过 $BIG 个 >20MB 文件）"
[ "$BIG" -gt 0 ] && log "跳过清单：$(tr '\n' ' ' < "$SKIPLIST" | cut -c1-400)"

# ---------- 3. 打包 + 压缩 ----------
T0=$(date +%s)
TARF=$STAGE/guoguo-core-$STAMP.tar
tar -cf "$TARF" -T "$LIST" 2>/dev/null || die "tar 打包失败"
DBONLY=$STAGE/dblist_db.txt
grep -vE '^openclaw\.json$' "$DBLIST" > "$DBONLY" 2>/dev/null || true
if [ -s "$DBONLY" ]; then
  tar -rf "$TARF" -C "$DBROOT" -T "$DBONLY" 2>/dev/null || log "⚠️ db 追加打包部分失败"
fi
if [ -f "$EXTRA/openclaw.json" ]; then
  tar -rf "$TARF" -C "$EXTRA" openclaw.json 2>/dev/null || log "⚠️ openclaw.json 追加失败"
fi
gzip -6 -f "$TARF" || die "gzip 失败"
GZ=$STAGE/$PKG
[ -s "$GZ" ] || die "打包产物不存在：$GZ"
GSZ=$(stat -c %s "$GZ")
TAR_SEC=$(( $(date +%s) - T0 ))
log "包体量 $PKG = $(numfmt --to=iec "$GSZ")（$GSZ 字节，打包+压缩 ${TAR_SEC}s）"

if [ "$GSZ" -gt "$MAX_BYTES" ]; then
  die "包 $(numfmt --to=iec "$GSZ") > 4GB 闸，白名单漏了大文件，中止"
fi

if [ "$DRY" = "1" ]; then
  log "[演练] 包 $(numfmt --to=iec "$GSZ")，将加密上传 → $REMOTE/$ENC，保留 $KEEP 天，不上传"
  rm -f "$GZ"; cleanup; exit 0
fi

# ---------- 4. 加密 ----------
[ -f "$PWFILE" ] || { openssl rand -base64 32 | tr -dc 'A-Za-z0-9' | cut -c1-32 > "$PWFILE"; chmod 600 "$PWFILE"; log "已生成加密密码文件 $PWFILE（700 目录 600 文件）"; }
[ -s "$PWFILE" ] || die "密码文件为空 $PWFILE"
ENC_F=$STAGE/$ENC
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:$PWFILE" -in "$GZ" -out "$ENC_F" || die "openssl 加密失败"
ESZ=$(stat -c %s "$ENC_F")
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$PWFILE" -in "$ENC_F" | tar -tzf - >/dev/null 2>&1 || die "加密包自检解密失败"
log "加密完成 $(numfmt --to=iec "$ESZ")，自检解密通过"
SHA=$(sha256sum "$GZ" | awk '{print $1}')

# ---------- 5. 上传 ----------
bash "$W/tools/baidu-pan.sh" mkdir "$REMOTE" >/dev/null 2>&1 || true
# 同日重跑：远端同名包会导致 BaiduPCS-Go 直接跳过，先删再传（只删本脚本命名的这一个）
if "$BIN" ls "$REMOTE" 2>/dev/null | grep -Fq "$ENC"; then
  log "远端已存在同名包（同日重跑），先删除：$ENC"
  "$BIN" rm "$REMOTE/$ENC" >>"$LOG" 2>&1 || die "删不掉同名远端包 $ENC"
fi
U0=$(date +%s)
bash "$W/tools/baidu-pan.sh" up "$ENC_F" "$REMOTE" 2>&1 | tee -a "$LOG" | tail -5
UP_SEC=$(( $(date +%s) - U0 ))
log "上传耗时 ${UP_SEC}s"

# ---------- 6. 远端核对 ----------
RAWSZ=$("$BIN" meta "$REMOTE/$ENC" 2>/dev/null | awk '/文件大小|Size/{print $2; exit}')
if [ -z "${RAWSZ:-}" ]; then
  RAWSZ=$("$BIN" ls "$REMOTE" 2>/dev/null | awk -v n="$ENC" '$0 ~ n {print $2; exit}')
fi
log "远端大小 $RAWSZ / 本地 $ESZ"
OK=0
RB=$(printf '%s' "${RAWSZ:-}" | tr -dc '0-9')
[ -n "${RB:-}" ] && [ "$RB" = "$ESZ" ] && OK=1
[ "$OK" = "1" ] && log "远端大小核对一致" || log "⚠️ 远端大小未核对上（$RAWSZ vs $ESZ）"

# ---------- 7. 可选下载回验 ----------
VOK="skipped"
if [ "$VERIFY" = "1" ]; then
  DLD=$STAGE/dl; mkdir -p "$DLD"
  bash "$W/tools/baidu-pan.sh" down "$REMOTE/$ENC" "$DLD" 2>&1 | tail -3
  D1=$(find "$DLD" -name "$ENC" -type f | head -1)
  if [ -n "${D1:-}" ]; then
    DSHA=$(openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$PWFILE" -in "$D1" 2>/dev/null | sha256sum | awk '{print $1}')
    if [ "$DSHA" = "$SHA" ]; then VOK="sha256-ok"; log "✅ 下载回验 sha256 一致 $SHA"; else VOK="sha256-mismatch"; log "❌ 回验不一致 local=$SHA remote=$DSHA"; fi
  else
    VOK="download-missing"; log "❌ 回验：下载文件找不到"
  fi
fi

# ---------- 8. 入账 ----------
python3 - "$LED" "$PKG" "$GSZ" "$ESZ" "$SHA" "$REMOTE/$ENC" "${RAWSZ:-}" "$UP_SEC" "$TAR_SEC" "$OK" "$VOK" "$NF" "$ND" <<'PY'
import sys,json,datetime,os
led,pkg,gsz,esz,sha,remote,rawsz,up,tar,ok,vok,nf,nd=sys.argv[1:14]
os.makedirs(os.path.dirname(led),exist_ok=True)
rec={"ts":datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
     "date":datetime.date.today().isoformat(),"pkg":pkg,
     "gz_bytes":int(gsz),"enc_bytes":int(esz),"sha256_tar_gz":sha,
     "remote":remote,"remote_size":(rawsz.strip().strip(",") or None),"size_match":ok=="1",
     "upload_seconds":int(up),"pack_seconds":int(tar),
     "files":int(nf),"dbs":int(nd),"verify":vok,
     "password_file":"~/.cloud-escrow/guoguo-core.pw","keep_days":7}
with open(led,"a") as f: f.write(json.dumps(rec,ensure_ascii=False)+"\n")
print("ledger ok")
PY

# ---------- 9. 保留 N 天 ----------
RLS=$("$BIN" ls "$REMOTE" 2>/dev/null | grep -oE 'guoguo-core-[0-9]{8}\.tar\.gz\.enc' | sort -u)
COUNT=$(printf '%s\n' "$RLS" | grep -c . || true)
log "远端现有 $COUNT 个备份包"
if [ "$COUNT" -gt "$KEEP" ]; then
  DEL=$(printf '%s\n' "$RLS" | sort | head -n $((COUNT-KEEP)))
  log "待删（保留最新 $KEEP 个）："; printf '%s\n' "$DEL" | sed 's/^/   /' | tee -a "$LOG"
  for f in $DEL; do
    [ -z "$f" ] && continue
    case "$f" in guoguo-core-*.tar.gz.enc) "$BIN" rm "$REMOTE/$f" >>"$LOG" 2>&1 && log "已删 $f";; *) log "跳过非本脚本文件 $f";; esac
  done
fi

cleanup
log "✅ 完成 $PKG 加密包 $(numfmt --to=iec "$ESZ") 上传 ${UP_SEC}s 大小匹配=$OK 回验=$VOK"
[ "$OK" = "1" ] || alert "⚠️ 百度网盘备份已上传但远端大小核对异常：$PKG（本地 $ESZ）"
exit 0
