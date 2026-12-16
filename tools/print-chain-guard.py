#!/usr/bin/env python3
"""print-chain-guard.py —— 送印链条变化自检 + PS 文件预检（2026-12-16 主公令）

背景：2026-12-16 #180/#181 白纸根因 = print-prep --ps 把整页 ASCII85 塞进一个
PostScript 字符串字面量（>65535 字节 → limitcheck）。链条平时没人盯，等出事才发现。
本工具做两件事：
  1) check  —— 比对链条工具（print-*.py/sh、txt2pdf.*、printer-status）的 sha256 基线，
               有改动就退出码 8（print-run.py 会自动调用并提示）
  2) file   —— 送印前预检某个 .ps：有没有超长字面量 / 有没有 currentfile 流式 / 有没有 showpage
  3) selftest —— 现造一页测试 PDF → print-prep --ps → 校验结构（可加 --print 真发一张）
  4) update  —— 自测通过后刷新基线

用法:
  print-chain-guard.py check [--quiet]
  print-chain-guard.py file /tmp/x.ps
  print-chain-guard.py selftest [--print]
  print-chain-guard.py update
"""
import argparse, hashlib, json, os, subprocess, sys, tempfile, time

BASE = os.environ.get("PRINT_CHAIN_BASELINE",
                      "/home/j/.openclaw/workspace/state/print/chain-baseline.json")
CHAIN = [
    "/home/j/.openclaw/workspace/tools/print-prep.py",
    "/home/j/.openclaw/workspace/tools/print-prep",
    "/home/j/.openclaw/workspace/tools/print-score.sh",
    "/home/j/.openclaw/workspace/tools/print-ipp.py",
    "/home/j/.openclaw/workspace/tools/print-hires.py",
    "/home/j/.openclaw/workspace/tools/print.py",
    "/home/j/.openclaw/workspace/tools/print-run.py",
    "/home/j/.openclaw/workspace/tools/printer-status.py",
    "/home/j/.openclaw/workspace/tools/txt2pdf.sh",
    "/home/j/.openclaw/workspace/tools/txt2pdf.js",
    "/home/j/openclaw-workspaces/print/tools/print-prep.py",
    "/home/j/openclaw-workspaces/print/tools/print-score.sh",
]
MAX_LITERAL = 60000   # PS 语言硬上限 65535，留余量


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_base():
    try:
        with open(BASE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def snapshot():
    out = {}
    for p in CHAIN:
        try:
            out[p] = sha(p)
        except FileNotFoundError:
            out[p] = None
    return out


def cmd_check(a):
    cur, old = snapshot(), load_base()
    if not old:
        print("无基线（先跑 selftest + update）")
        return 8
    changed = [p for p in cur if cur[p] != old.get(p)]
    if not changed:
        if not a.quiet:
            print("链条未变（%d 个文件一致）" % len(cur))
        return 0
    lines = []
    for p in changed:
        st = "新增" if p not in old else ("消失" if cur[p] is None else "改动")
        lines.append("  %s %s" % (st, p))
    print("⚠ 送印链条有改动（%d 处）：\n%s\n→ 请先跑 print-chain-guard.py selftest 验证，再 update 基线" % (len(changed), "\n".join(lines)))
    return 8


def ps_preflight(path):
    """返回 (ok, 信息列表)"""
    msgs, ok = [], True
    d = open(path, "rb").read()
    if not d.lstrip().startswith(b"%!PS"):
        msgs.append("✗ 不是 PS 文件头"); ok = False
    n_show = d.count(b"showpage")
    if n_show == 0:
        msgs.append("✗ 没有 showpage（不会出纸）"); ok = False
    # 最长 token（按空白切）：PS 字符串字面量 >65535 会 limitcheck
    longest = 0
    for tok in d.split():
        if len(tok) > longest:
            longest = len(tok)
    if longest > MAX_LITERAL:
        ok = False
        msgs.append("✗ 有超长 token %d 字节（>%d）—— 老式内嵌字面量，会 limitcheck/白纸" % (longest, MAX_LITERAL))
    has_stream = b"/DataSource currentfile" in d
    if b"/ASCII85Decode" in d and not has_stream:
        ok = False; msgs.append("✗ 有 ASCII85 但不是 currentfile 流式")
    msgs.append("%s PS %d 页 · %.0fKB · 最长token %d · currentfile=%s" %
                ("✓" if ok else "✗", n_show, len(d) / 1024, longest, "yes" if has_stream else "no"))
    return ok, msgs


def cmd_file(a):
    if not os.path.exists(a.path):
        print("✗ 文件不存在:", a.path); return 1
    ok, msgs = ps_preflight(a.path)
    print("\n".join(msgs))
    return 0 if ok else 1


def cmd_selftest(a):
    from PIL import Image, ImageDraw
    tmp = tempfile.mkdtemp(prefix="chainguard-")
    im = Image.new("RGB", (1654, 2339), "white")
    dr = ImageDraw.Draw(im)
    for i in range(18):
        dr.text((160, 200 + i * 90), "CHAIN SELFTEST 2026-12-16 line %02d  中文链路自测 %02d" % (i, i), fill=(20, 20, 20))
    pdf = os.path.join(tmp, "selftest.pdf"); im.save(pdf, "PDF", resolution=150)
    out = os.path.join(tmp, "selftest")
    r = subprocess.run(["/home/j/.openclaw/workspace/tools/print-prep", pdf, "--ps", "--paper", "a4", "--out", out],
                       capture_output=True, text=True, timeout=180)
    ps = out + ".ps"
    if r.returncode != 0 or not os.path.exists(ps):
        print("✗ print-prep --ps 失败:", r.stderr[-400:]); return 1
    ok, msgs = ps_preflight(ps)
    print("\n".join(msgs))
    if not ok:
        print("✗ 自测不通过（结构）"); return 1
    if a.print:
        rr = subprocess.run(["/home/j/.openclaw/workspace/tools/print-run.py", "--wait", "120", "--",
                             "/home/j/.openclaw/workspace/tools/print.py", "--host", "192.168.1.80", ps],
                            capture_output=True, text=True, timeout=300)
        print(rr.stdout[-800:]); print(rr.stderr[-300:])
        if rr.returncode != 0:
            print("✗ 自测送印失败 rc=%d" % rr.returncode); return 1
        print("✓ 自测样张已出纸（请人工看纸）:", ps)
    print("✓ 自测通过")
    return 0


def cmd_update(a):
    os.makedirs(os.path.dirname(BASE), exist_ok=True)
    snap = snapshot()
    snap["_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(BASE, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print("基线已更新:", BASE, "(%d 项)" % (len(snap) - 1))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("--quiet", action="store_true")
    f = sub.add_parser("file"); f.add_argument("path")
    s = sub.add_parser("selftest"); s.add_argument("--print", action="store_true")
    sub.add_parser("update")
    a = ap.parse_args()
    fn = {"check": cmd_check, "file": cmd_file, "selftest": cmd_selftest, "update": cmd_update}[a.cmd]
    sys.exit(fn(a))


if __name__ == "__main__":
    main()
