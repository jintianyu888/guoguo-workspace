#!/usr/bin/env python3
"""print-run.py —— 统一送印闸门：自检 → 送印 → 出纸确认 → 记账。

铁律落地：只有「总印量计数器增加」才算真出纸，退出码 0 才是已完成。

用法:
  print-run.py -- <送印命令...>
  print-run.py --wait 240 -- <送印命令...>          # 最多等 240 秒
  print-run.py --submit -- <送印命令...>            # 只送印立刻返回（退出码 6），中间可发「已开始投送」通知
  print-run.py --confirm [--wait 240]              # 接 --submit，轮询计数器等出纸（0/4）
  print-run.py --allow-problem -- <命令...>          # 明知缺纸也要送（谨慎）
  print-run.py --dry -- <命令...>                    # 只自检不送印
  print-run.py --no-blank-guard -- <命令...>         # 跳过送印前白页预检（默认开）

退出码:
  0 出纸已确认（计数器增加）
  3 开印前自检不通过，未送印
  4 已送出但未确认出纸（超时/计数器没动）—— 需人工看纸
  5 送印命令本身失败
  6 --submit 已送出，等待 --confirm（已开始投送）
"""
import argparse, datetime, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATUS = os.path.join(HERE, "printer-status.py")
STATE_DIR = os.environ.get("PRINT_STATE_DIR", "/home/j/.openclaw/workspace/state/print")
LOG = os.path.join(STATE_DIR, "print-run.log")
PENDING = os.path.join(STATE_DIR, "pending.json")
BLANK_GUARD_PCT = 0.2   # 白页阈值：100dpi 渲染页面暗像素占比低于此百分比判疑似白页
BLANK_GUARD_DPI = 100


def call(args, timeout=120):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def status_json(paper=None):
    args = [sys.executable, STATUS, "--json"]
    if paper:
        args += ["--paper", paper]
    r = call(args, timeout=60)
    try:
        return json.loads(r.stdout)
    except Exception:  # noqa: BLE001
        return None, r


def counter_now():
    r = call([sys.executable, STATUS, "--usage", "--json"], timeout=40)
    try:
        return int(json.loads(r.stdout)["counter"])
    except Exception:  # noqa: BLE001
        return None


def log(line):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), line))


def wait_confirm(base, t0, a, cmd):
    """出纸确认：看计数器有没有涨。"""
    if base is not None:
        deadline = time.time() + a.wait
        last_queue = None
        while time.time() < deadline:
            time.sleep(a.poll)
            cur = counter_now()
            if cur is None:
                continue
            if cur > base:
                pages = cur - base
                print("✓ 出纸已确认：计数器 %d → %d，本单 %d 页（%.1f 秒）" % (base, cur, pages, time.time() - t0))
                call([sys.executable, STATUS, "--snapshot"], timeout=40)
                log("CONFIRMED pages=%d counter=%d->%d cmd=%s" % (pages, base, cur, " ".join(cmd)))
                return 0
            j = call([sys.executable, STATUS, "--jobs", "--json"], timeout=40)
            try:
                jd = json.loads(j.stdout)
                last_queue = len(jd.get("jobs") or []) if jd.get("ok") else last_queue
            except Exception:  # noqa: BLE001
                pass
        print("✗ 已送出但 %d 秒内计数器没有变化 —— 请到机器看是否有纸/是否卡在队列（队列状态: %s）"
              % (a.wait, "空" if last_queue == 0 else (("剩 %s 个任务" % last_queue) if last_queue is not None else "未知")),
              flush=True)
        call([sys.executable, STATUS, "--snapshot"], timeout=40)
        log("UNCONFIRMED counter=%d unchanged cmd=%s" % (base, " ".join(cmd)))
        return 4

    print("· 无计数器基线，无法机器确认出纸，请人工看一眼", flush=True)
    log("UNCONFIRMED no-baseline cmd=%s" % " ".join(cmd))
    return 4


def blank_guard(pdfs):
    """送印前白页预检：100dpi 渲染，暗像素占比 < BLANK_GUARD_PCT 判疑似白页。

    返回 True=命中白页要阻断；False=通过/无 PDF/检测不可用。
    任何异常一律放行（宁可漏检不可误拦）。
    """
    try:
        import pypdfium2 as pdfium
    except Exception as e:  # noqa: BLE001
        print("· 白页预检跳过（pypdfium2 不可用：%s）" % e, flush=True)
        return False
    hits = []
    for path in pdfs:
        name = os.path.basename(path)
        try:
            doc = pdfium.PdfDocument(path)
            n = len(doc)
            lo, lo_page = None, 0
            for i in range(n):
                pg = doc[i].render(scale=BLANK_GUARD_DPI / 72.0).to_pil().convert("L")
                hist = pg.histogram()
                dark = sum(hist[:201])                # 灰度 <=200 视为墨
                tot = float(pg.width * pg.height) or 1.0
                pct = 100.0 * dark / tot
                if lo is None or pct < lo:
                    lo, lo_page = pct, i + 1
                if pct < BLANK_GUARD_PCT:
                    hits.append((name, i + 1, pct))
            if lo is not None:
                print("· 白页预检：%s %d 页，最低暗像素 %.3f%%（第 %d 页）" % (name, n, lo, lo_page), flush=True)
        except Exception as e:  # noqa: BLE001
            print("· 白页预检异常（忽略，继续）：%s: %s" % (name, e), flush=True)
    if hits:
        print("✗ 白页预检不通过（疑似白页），已停止送印：", flush=True)
        for name, pno, pct in hits:
            print("   · %s 第 %d 页：暗像素 %.3f%%（< %.1f%%）" % (name, pno, pct, BLANK_GUARD_PCT), flush=True)
        log("BLANK-GUARD blocked " + " ; ".join("%s#p%d=%.3f%%" % h for h in hits))
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", type=int, default=240, help="等待出纸确认的最长秒数（默认 240）")
    ap.add_argument("--poll", type=int, default=5, help="轮询间隔秒（默认 5）")
    ap.add_argument("--allow-problem", action="store_true", help="自检异常也照样送印")
    ap.add_argument("--dry", action="store_true", help="只跑自检，不送印")
    ap.add_argument("--no-blank-guard", action="store_true", help="跳过送印前白页预检（默认开）")
    ap.add_argument("--submit", action="store_true", help="送印后立刻返回（退出码 6），等待用 --confirm")
    ap.add_argument("--confirm", action="store_true", help="读取 --submit 留下的基线，轮询等出纸")
    ap.add_argument("--paper", choices=["a4", "a3"], help="本次纸型，只校验对应纸盒（A4=盒1，A3=盒2）")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = [c for c in a.cmd if c != "--"]
    if a.submit and a.confirm:
        print("用法: --submit 和 --confirm 不能同时用", file=sys.stderr)
        return 2
    if a.confirm:
        try:
            stt = json.load(open(PENDING, encoding="utf-8"))
            base = stt.get("base")
            t0 = float(stt.get("t0", time.time()))
            cmd = stt.get("cmd") or cmd
        except Exception as e:  # noqa: BLE001
            print("✗ 读不到待确认的送印记录（%s）" % e, file=sys.stderr)
            return 5
        print("· 核对出纸中（基线计数器 %s）…" % base, flush=True)
        return wait_confirm(base, t0, a, cmd)
    if not cmd and not a.dry:
        print("用法: print-run.py [选项] -- <送印命令...>", file=sys.stderr)
        return 2

    # 0) 链条变化 + PS 文件预检（2026-12-16 主公令：链条变了要先知道、先自测）
    _guard = os.path.join(HERE, "print-chain-guard.py")
    if os.path.exists(_guard):
        try:
            g0 = call([sys.executable, _guard, "check", "--quiet"], timeout=60)
            if g0.returncode == 8:
                print("· " + (g0.stdout or "").strip().replace("\n", "\n  "))
                log("CHAIN_CHANGED " + (g0.stdout or "").strip().replace("\n", " | "))
            for _arg in cmd:
                if _arg.lower().endswith(".ps") and os.path.exists(_arg):
                    g1 = call([sys.executable, _guard, "file", _arg], timeout=60)
                    if g1.returncode != 0:
                        print("✗ PS 文件预检不通过，已停止送印：\n" + (g1.stdout or g1.stderr).strip(), flush=True)
                        log("BLOCKED_PS_PREFLIGHT " + _arg)
                        return 3
        except Exception as _e:  # noqa: BLE001
            print("· 链条守护异常（忽略，继续）:", _e)

    # 1) 开印前自检
    st = status_json(a.paper)
    if not isinstance(st, dict):
        print("✗ 自检失败：查不到打印机状态，已停止送印（避免打废纸）", flush=True)
        log("BLOCKED 自检不可用 cmd=%s" % " ".join(cmd))
        return 3
    if st.get("verdict") == "problem" and not a.allow_problem:
        print("✗ 自检不通过，已停止送印：", flush=True)
        for p in st.get("problems") or []:
            print("   · %s" % p, flush=True)
        log("BLOCKED 自检异常 %s cmd=%s" % (";".join(st.get("problems") or []), " ".join(cmd)))
        return 3
    for n in st.get("notes") or []:
        print("· 提示：%s" % n)

    # 1.5) 白页预检（默认开；--no-blank-guard 可关；异常放行）
    if not a.no_blank_guard:
        _pdfs = [x for x in cmd if x.lower().endswith(".pdf") and os.path.isfile(x)]
        if _pdfs and blank_guard(_pdfs):
            return 3

    if a.dry:
        print("✓ 自检通过（dry-run，未送印）")
        return 0

    # 2) 记基线
    base = counter_now()
    if base is None:
        print("· 注意：取不到总计数器，出纸将无法机器确认（仍继续送印）")

    # 3) 送印
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=a.wait + 120)
    except subprocess.TimeoutExpired:
        print("✗ 送印命令超时未返回", flush=True)
        log("SENDFAIL timeout cmd=%s" % " ".join(cmd))
        return 5
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if out:
        print(out)
    if r.returncode != 0:
        print("✗ 送印命令失败（退出码 %d）" % r.returncode, flush=True)
        if err:
            print(err[-800:], flush=True)
        log("SENDFAIL rc=%d cmd=%s err=%s" % (r.returncode, " ".join(cmd), err[-200:]))
        return 5
    send_s = time.time() - t0

    if a.submit:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = PENDING + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"base": base, "t0": t0, "cmd": cmd, "paper": a.paper,
                       "at": datetime.datetime.now().isoformat(timespec="seconds")}, f, ensure_ascii=False)
        os.replace(tmp, PENDING)
        print("📤 已开始投送（%.1f 秒）——等待出纸确认" % send_s, flush=True)
        log("SUBMITTED base=%s cmd=%s" % (base, " ".join(cmd)))
        return 6

    print("· 已送出（%.1f 秒），开始核对出纸…" % send_s, flush=True)
    return wait_confirm(base, t0, a, cmd)


if __name__ == "__main__":
    sys.exit(main())
