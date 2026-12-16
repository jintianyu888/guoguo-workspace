#!/usr/bin/env python3
# sidecar-verify.py v1.1 (2026-12-16) -- 9p 大文件哈希抖动根治：64MB 分块哈希内核 + --winfs 裁判
# 方案: docs/方案-9p大文件校验口径改造-20261216-v2.md 第2/4节
# 用法:
#   sidecar-verify.py make <file> [--block 64M] [--force] [--winfs]
#   sidecar-verify.py check <file> [--block 64M] [--winfs]
#   sidecar-verify.py gen <file> [--block 64M] [--winfs]
#   --block 省略时: check/make 自动继承 blocks.json 里的 block 值；无则 64M
#   --winfs 默认关；开时用 Windows 侧 certutil(优先)/Get-FileHash 做独立裁判
# rc: 0 = ok/已判飘   1 = 拒写或判坏   2 = 工具失败   3 = 超时
# 日志: state/work/sidecar-verify.jsonl (一行一 JSON, 追加带排他锁)
import os, sys, json, time, hashlib, fcntl, datetime, subprocess

BLOCK = 64 * 1024 * 1024
BIG = 8 * 1024 * 1024
WS = "/home/j/.openclaw/workspace"
LOG = os.path.join(WS, "state/work/sidecar-verify.jsonl")
JUDGE_DIR = os.path.join(WS, "state/work/winfs-judge")
SELFTEST = "/mnt/d/.openclaw-tmp/winfs-selftest-32m.bin"
SELFTEST_SHA = os.path.join(JUDGE_DIR, "selftest.sha256")
WIN_MAP = {"/mnt/c": "C:", "/mnt/d": "D:", "/mnt/e": "E:", "/mnt/f": "F:", "/mnt/g": "G:", "/mnt/h": "H:", "/mnt/x": "X:"}
CERTUTIL = "/mnt/c/Windows/System32/certutil.exe"
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"

def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

def jlog(rec):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                f.write(json.dumps(rec, ensure_ascii=False) + chr(10))
                f.flush()
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass

BLOCKS_DIR = os.path.join(WS, "state/blocks")

def blocks_path(path):
    key = path.strip("/").replace("/", "__")
    return os.path.join(BLOCKS_DIR, key + ".blocks.json")

def parse_block(s):
    s = str(s).strip().upper()
    if s.endswith("M"):
        return int(s[:-1]) * 1024 * 1024
    if s.endswith("K"):
        return int(s[:-1]) * 1024
    return int(s)

def drop_cache(fd):
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except Exception:
        pass

_RETRY = [0]

def _bread(f, n, retries=4):
    last = None
    for a in range(retries):
        try:
            return f.read(n)
        except OSError as e:
            last = e
            _RETRY[0] += 1
            time.sleep(2 + 3 * a)
    raise last

def read_forward(path, bs):
    st = os.stat(path)
    size = st.st_size
    n = (size + bs - 1) // bs
    blocks = []
    full = hashlib.sha256()
    f = open(path, "rb")
    fcntl.flock(f.fileno(), fcntl.LOCK_SH)
    try:
        for i in range(n):
            h = hashlib.sha256()
            left = min(bs, size - i * bs)
            while left > 0:
                buf = _bread(f, min(BIG, left))
                if not buf:
                    raise IOError("short read at block %d" % i)
                h.update(buf)
                full.update(buf)
                left -= len(buf)
            blocks.append(h.hexdigest())
            try:
                os.posix_fadvise(f.fileno(), i * bs, min(bs, size - i * bs), os.POSIX_FADV_DONTNEED)
            except Exception:
                pass
        drop_cache(f.fileno())
    finally:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        f.close()
    return size, int(st.st_mtime), blocks, full.hexdigest()

def read_blocks(path, idxs, bs):
    st = os.stat(path)
    size = st.st_size
    out = {}
    f = open(path, "rb")
    try:
        drop_cache(f.fileno())
        for i in sorted(idxs, reverse=True):
            f.seek(i * bs)
            h = hashlib.sha256()
            left = min(bs, size - i * bs)
            while left > 0:
                buf = _bread(f, min(BIG, left))
                if not buf:
                    raise IOError("short read at block %d" % i)
                h.update(buf)
                left -= len(buf)
            out[i] = h.hexdigest()
            try:
                os.posix_fadvise(f.fileno(), i * bs, min(bs, size - i * bs), os.POSIX_FADV_DONTNEED)
            except Exception:
                pass
    finally:
        f.close()
    return out

def read_sha256(path):
    try:
        with open(path + ".sha256") as f:
            line = f.readline().strip()
        h = line.split()[0].lower()
        if len(h) == 64 and all(c in "0123456789abcdef" for c in h):
            return h
    except Exception:
        pass
    return None

# ---------------- --winfs 裁判层 ----------------
def winpath(p):
    for k, v in WIN_MAP.items():
        if p == k or p.startswith(k + "/"):
            return v + p[len(k):].replace("/", chr(92))
    return None

def save_raw(tag, text):
    try:
        os.makedirs(JUDGE_DIR, exist_ok=True)
        fn = os.path.join(JUDGE_DIR, "%s-%s.txt" % (datetime.datetime.now().strftime("%Y%m%d-%H%M%S"), tag))
        with open(fn, "w") as f:
            f.write(text)
        return fn
    except Exception:
        return None

def _dec(b):
    if b is None:
        return ""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:
            pass
    return b.decode("latin-1", errors="replace")

def run_tool(wp, timeout, tag):
    # certutil 优先；失败再 PowerShell Get-FileHash
    attempts = []
    if os.path.exists(CERTUTIL):
        attempts.append(("certutil", [CERTUTIL, "-hashfile", wp, "SHA256"]))
    if os.path.exists(POWERSHELL):
        ps = "(Get-FileHash -Algorithm SHA256 -LiteralPath '" + wp.replace(chr(39), chr(39) * 2) + "').Hash"
        attempts.append(("powershell", [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", ps]))
    if not attempts:
        return {"ok": False, "rc": 2, "err": "no_win_tool", "tool": "none"}
    last = None
    for tool, cmd in attempts:
        t0 = time.time()
        to = False
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                out, _ = p.communicate(timeout=timeout)
                out = _dec(out)
                rcv = p.returncode
            except subprocess.TimeoutExpired:
                p.kill()
                try:
                    out, _ = p.communicate(timeout=15)
                    out = _dec(out)
                except Exception:
                    out = ""
                rcv = -999
                to = True
        except Exception as e:
            out = str(e)
            rcv = -998
        raw = "cmd: %s" % " ".join(cmd) + chr(10) + "tool: %s rc: %s elapsed_s: %.1f" % (tool, rcv, time.time() - t0) + chr(10) + "---" + chr(10) + (out if isinstance(out, str) else _dec(out))
        rfn = save_raw(tag + "-" + tool, raw)
        if to:
            return {"ok": False, "rc": 3, "err": "timeout", "tool": tool, "raw_file": rfn}
        if rcv == 0:
            got = None
            for line in (out or "").splitlines():
                s = line.strip().replace(" ", "")
                if len(s) == 64 and all(c in "0123456789abcdefABCDEF" for c in s):
                    got = s.lower(); break
            if got:
                return {"ok": True, "hash": got, "tool": tool, "raw_file": rfn}
            last = {"ok": False, "rc": 2, "err": "parse_fail:" + tool, "tool": tool, "raw_file": rfn}
        else:
            last = {"ok": False, "rc": 2, "err": "rc=%s:%s" % (rcv, tool), "tool": tool, "raw_file": rfn}
    return last

def ensure_selftest():
    # 32MB 已知真值样例（内容由本脚本确定性生成，sha 在生成时同算，不经 9p 回读）
    if os.path.exists(SELFTEST) and os.path.exists(SELFTEST_SHA):
        try:
            with open(SELFTEST_SHA) as f:
                v = f.read().strip()
            if len(v) == 64:
                return True, v
        except Exception:
            pass
    try:
        os.makedirs(os.path.dirname(SELFTEST), exist_ok=True)
        base = b""
        for i in range(256):
            base += hashlib.sha256(b"openclaw-winfs-selftest-v1-" + str(i).encode()).digest()
        blob = base * 4100  # ~10.5MB? adjust to reach >=32MB
        total = 32 * 1024 * 1024
        h = hashlib.sha256()
        with open(SELFTEST, "wb") as f:
            left = total
            while left > 0:
                chunk = base * min(64, (left + len(base) - 1) // len(base))
                chunk = chunk[:left]
                f.write(chunk)
                h.update(chunk)
                left -= len(chunk)
        os.makedirs(JUDGE_DIR, exist_ok=True)
        with open(SELFTEST_SHA, "w") as f:
            f.write(h.hexdigest() + chr(10))
        return True, h.hexdigest()
    except Exception as e:
        return False, str(e)

def judge_selftest():
    ok, want = ensure_selftest()
    if not ok:
        return {"ok": False, "rc": 2, "err": "selftest_create_fail: " + str(want)}
    wp = winpath(SELFTEST)
    if not wp:
        return {"ok": False, "rc": 2, "err": "selftest_no_winmap"}
    r = run_tool(wp, 300, "selftest")
    r["selftest_expected"] = want
    if r.get("ok") and r.get("hash") != want:
        return {"ok": False, "rc": 2, "err": "selftest_hash_mismatch", "got": r.get("hash"), "raw_file": r.get("raw_file"), "tool": r.get("tool")}
    return r

def win_judge(path, timeout=7200):
    sc = judge_selftest()
    if not sc.get("ok"):
        return {"ok": False, "rc": sc.get("rc", 2), "err": "selftest_fail:" + str(sc.get("err")), "selftest": sc}
    wp = winpath(path)
    if not wp:
        return {"ok": False, "rc": 2, "err": "no_win_mapping", "selftest": sc}
    r = run_tool(wp, timeout, "judge")
    r["winpath"] = wp
    r["selftest"] = {"ok": True, "tool": sc.get("tool"), "raw_file": sc.get("raw_file")}
    return r

def judge_brief(r):
    return {"ok": r.get("ok"), "rc": r.get("rc"), "err": r.get("err"), "tool": r.get("tool"),
            "hash_prefix": (r.get("hash") or "")[:16], "raw_file": r.get("raw_file"),
            "selftest": r.get("selftest")}

# ---------------- 子命令 ----------------
def load_block(path):
    try:
        with open(blocks_path(path)) as f:
            return json.load(f).get("block")
    except Exception:
        return None

def cmd_make(path, bs_opt, force):
    bs = bs_opt or load_block(path) or BLOCK
    rec = {"ts": now(), "op": "make", "file": path, "block": bs}
    t0 = time.time()
    want = read_sha256(path)
    if want is None:
        print("REFUSE: no .sha256 to compare (refuse to build baseline from single read)")
        rec.update({"rc": 1, "verdict": "no_ref"}); jlog(rec); return 1
    bf = blocks_path(path)
    if os.path.exists(bf) and not force:
        print("REFUSE: blocks.json exists (use --force)")
        rec.update({"rc": 1, "verdict": "exists"}); jlog(rec); return 1
    size, mt, blocks, full = read_forward(path, bs)
    rec.update({"size": size, "mtime": mt, "bytes_read": size})
    if full != want:
        print("REFUSE: full hash != .sha256 (read=%s want=%s)" % (full[:16], want[:16]))
        rec.update({"rc": 1, "verdict": "full_mismatch", "full": full, "want": want})
        jlog(rec)
        return 1
    obj = {"algo": "sha256", "block": bs, "size": size, "mtime": mt, "n": len(blocks),
           "full": full, "blocks": blocks, "created_at": now(),
           "method": "single-read-matched-sha256"}
    tmp = bf + ".tmp"
    os.makedirs(BLOCKS_DIR, exist_ok=True)
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, bf)
    rec.update({"rc": 0, "verdict": "ok", "elapsed_s": round(time.time() - t0, 1)})
    jlog(rec)
    print("OK make blocks=%d full=%s" % (len(blocks), full[:16]))
    return 0

def cmd_check(path, bs_opt, winfs):
    rec = {"ts": now(), "op": "check", "file": path, "winfs": bool(winfs)}
    t0 = time.time()
    st0 = os.stat(path)
    rec["size_before"] = st0.st_size
    rec["mtime_before"] = int(st0.st_mtime)
    bf = blocks_path(path)
    if os.path.exists(bf):
        with open(bf) as f:
            ref = json.load(f)
        ref_blocks = ref.get("blocks") or []
        bs = bs_opt or ref.get("block") or BLOCK
        rec["block"] = bs
        if ref.get("block") != bs or ref.get("size") != st0.st_size:
            print("REFUSE: blocks.json stale (block/size mismatch)")
            rec.update({"rc": 2, "verdict": "sidecar_stale"}); jlog(rec); return 2
        size, mt, blocks, full = read_forward(path, bs)
        rec["bytes_read"] = size
        rec["reads"] = 1
        diff = [i for i in range(len(ref_blocks)) if i >= len(blocks) or blocks[i] != ref_blocks[i]]
        if not diff:
            st1 = os.stat(path)
            if st1.st_size != st0.st_size or int(st1.st_mtime) != int(st0.st_mtime):
                print("REFUSE: file changed during check")
                rec.update({"rc": 2, "verdict": "changed_during_check"}); jlog(rec); return 2
            rec.update({"rc": 0, "verdict": "ok", "elapsed_s": round(time.time() - t0, 1),
                        "size_after": st1.st_size, "mtime_after": int(st1.st_mtime)})
            jlog(rec)
            print("OK check blocks=%d full=%s" % (len(blocks), full[:16]))
            return 0
        offs = [i * bs for i in diff[:50]]
        print("DIFF blocks=%d offsets=%s -> reread only diff blocks" % (len(diff), offs[:6]))
        r2 = read_blocks(path, diff, bs)
        rec["reads"] = 2
        diff2 = [i for i in diff if r2.get(i) != ref_blocks[i]]
        rec["diff_offsets"] = offs
        rec["diff_blocks"] = len(diff)
        if not diff2:
            st1 = os.stat(path)
            rec.update({"rc": 0, "verdict": "glitch", "elapsed_s": round(time.time() - t0, 1),
                        "size_after": st1.st_size, "mtime_after": int(st1.st_mtime)})
            jlog(rec)
            print("GLITCH: reread matched baseline on %d blocks (9p read jitter)" % len(diff))
            return 0
        r3 = read_blocks(path, diff2, bs)
        rec["reads"] = 3
        bad = []
        glitch = []
        for i in diff:
            v1 = blocks[i] if i < len(blocks) else None
            vs = [v for v in (v1, r2.get(i), r3.get(i)) if v]
            if not vs:
                bad.append(i); continue
            top = max(set(vs), key=lambda v: vs.count(v))
            if top == ref_blocks[i]:
                glitch.append(i)
            else:
                bad.append(i)
        rec["glitch_blocks"] = len(glitch)
        rec["bad_blocks"] = len(bad)
        rec["bad_offsets"] = [i * bs for i in bad[:50]]
        st1 = os.stat(path)
        rec.update({"size_after": st1.st_size, "mtime_after": int(st1.st_mtime),
                    "elapsed_s": round(time.time() - t0, 1)})
        if not bad:
            rec.update({"rc": 0, "verdict": "glitch"}); jlog(rec)
            print("GLITCH: majority matched baseline (%d blocks)" % len(glitch))
            return 0
        if winfs and ref.get("full"):
            jr = win_judge(path)
            rec["judge"] = judge_brief(jr)
            if jr.get("ok") and jr.get("hash") == ref.get("full"):
                rec.update({"rc": 0, "verdict": "glitch_judge"}); jlog(rec)
                print("GLITCH(winfs judge matched baseline): %s" % jr.get("hash")[:16])
                return 0
            if not jr.get("ok"):
                rec.update({"rc": jr.get("rc", 2), "verdict": "judge_error"}); jlog(rec)
                print("JUDGE_ERROR rc=%s err=%s" % (jr.get("rc"), jr.get("err")))
                return jr.get("rc", 2)
        rec.update({"rc": 1, "verdict": "bad"}); jlog(rec)
        print("BAD: %d blocks differ from baseline after 3 reads; offsets=%s" % (len(bad), rec["bad_offsets"][:6]))
        return 1
    # legacy fallback: only .sha256, no blocks.json
    bs = bs_opt or BLOCK
    rec["block"] = bs
    want = read_sha256(path)
    if want is None:
        print("REFUSE: no blocks.json and no .sha256")
        rec.update({"rc": 2, "verdict": "no_sidecar"}); jlog(rec); return 2
    size, mt, blocks, full = read_forward(path, bs)
    rec["bytes_read"] = size; rec["reads"] = 1
    if full == want:
        rec.update({"rc": 0, "verdict": "ok_legacy"}); jlog(rec)
        print("OK check (legacy full-hash) %s" % full[:16]); return 0
    size2, mt2, blocks2, full2 = read_forward(path, bs)
    rec["bytes_read"] += size2; rec["reads"] = 2
    if full2 == want:
        rec.update({"rc": 0, "verdict": "glitch_legacy"}); jlog(rec)
        print("GLITCH: 2nd full read matched .sha256 (1st=%s)" % full[:16]); return 0
    rec.update({"rc": 1, "verdict": "bad_legacy", "full": full, "full2": full2, "want": want}); jlog(rec)
    print("BAD: two full reads %s / %s both != .sha256 %s" % (full[:16], full2[:16], want[:16]))
    return 1

def cmd_gen(path, bs_opt, winfs):
    bs = bs_opt or BLOCK
    rec = {"ts": now(), "op": "gen", "file": path, "block": bs, "winfs": bool(winfs)}
    t0 = time.time()
    st0 = os.stat(path)
    rec["size_before"] = st0.st_size; rec["mtime_before"] = int(st0.st_mtime)
    size, mt, blocks, full = read_forward(path, bs)
    n = len(blocks)
    r2 = read_blocks(path, list(range(n)), bs)
    rec["reads"] = 2
    rec["bytes_read"] = size * 2
    diff = [i for i in range(n) if r2.get(i) != blocks[i]]
    if diff:
        rec["diff_offsets"] = [i * bs for i in diff[:50]]
        rec.update({"rc": 1, "verdict": "two_reads_differ"}); jlog(rec)
        print("REFUSE: forward/reverse reads differ on %d blocks, offsets=%s" % (len(diff), rec["diff_offsets"][:6]))
        return 1
    if not winfs:
        rec.update({"rc": 1, "verdict": "need_judge", "full": full})
        jlog(rec)
        print("TWO-READ-CONSISTENT full=%s but no independent judge (use --winfs) -> refuse to write baseline" % full[:16])
        return 1
    jr = win_judge(path)
    rec["judge"] = judge_brief(jr)
    if not jr.get("ok"):
        rec.update({"rc": jr.get("rc", 2), "verdict": "judge_error"}); jlog(rec)
        print("JUDGE_ERROR rc=%s err=%s" % (jr.get("rc"), jr.get("err")))
        return jr.get("rc", 2)
    if jr.get("hash") != full:
        rec.update({"rc": 1, "verdict": "judge_mismatch", "full": full, "judge_hash": jr.get("hash")}); jlog(rec)
        print("REFUSE: winfs judge %s != two-read full %s" % (jr.get("hash")[:16], full[:16]))
        return 1
    st1 = os.stat(path)
    if st1.st_size != st0.st_size or int(st1.st_mtime) != int(st0.st_mtime):
        print("REFUSE: file changed during gen")
        rec.update({"rc": 2, "verdict": "changed_during_gen"}); jlog(rec); return 2
    bf = blocks_path(path)
    obj = {"algo": "sha256", "block": bs, "size": size, "mtime": mt, "n": n,
           "full": full, "blocks": blocks, "created_at": now(),
           "method": "two-read-reverse-plus-winfs-judge", "judge_tool": jr.get("tool")}
    tmp = bf + ".tmp"
    os.makedirs(BLOCKS_DIR, exist_ok=True)
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, bf)
    wrote_sha = False
    if read_sha256(path) is None:
        stmp = path + ".sha256.tmp"
        with open(stmp, "w") as f:
            f.write(full + "  " + os.path.basename(path) + chr(10))
        os.replace(stmp, path + ".sha256")
        wrote_sha = True
    rec.update({"rc": 0, "verdict": "ok", "wrote_blocks": True, "wrote_sha256": wrote_sha,
                "elapsed_s": round(time.time() - t0, 1), "size_after": st1.st_size, "mtime_after": int(st1.st_mtime)})
    jlog(rec)
    print("OK gen blocks=%d full=%s (winfs judge %s confirmed)" % (n, full[:16], jr.get("tool")))
    return 0

def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__ or "usage: sidecar-verify.py make|check|gen <file> [--block 64M] [--force] [--winfs]")
        return 0
    op = argv[1]
    args = argv[2:]
    block = None
    force = False
    winfs = False
    files = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--block":
            i += 1; block = parse_block(args[i])
        elif a == "--force":
            force = True
        elif a == "--winfs":
            winfs = True
        else:
            files.append(a)
        i += 1
    if not files:
        print("missing file"); return 2
    rc = 0
    for f in files:
        if op == "make":
            rc = max(rc, cmd_make(f, block, force))
        elif op == "check":
            rc = max(rc, cmd_check(f, block, winfs))
        elif op == "gen":
            rc = max(rc, cmd_gen(f, block, winfs))
        else:
            print("unknown op: " + op); return 2
    return rc

if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except IOError as e:
        print("IOERROR: %s" % e)
        jlog({"ts": now(), "rc": 2, "verdict": "ioerror", "err": str(e)})
        sys.exit(2)
    except Exception as e:
        print("ERROR: %s" % e)
        jlog({"ts": now(), "rc": 2, "verdict": "error", "err": str(e)})
        sys.exit(2)