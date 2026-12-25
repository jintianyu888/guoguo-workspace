#!/usr/bin/env python3
"""print-run-selftest.py —— print-run.py 白页预检（blank guard）自测

两项必测（2026-12-25 果果要求）：
  A. 纯白 PDF 必须被拦：print-run.py --dry -- blank.pdf → 退出码 3 + 输出含「白页预检不通过」
  B. 致爱丽丝（真实乐谱）必须过：print-run.py --dry -- 致爱丽丝.pdf → 退出码 0
另测：--no-blank-guard 时纯白 PDF 放行（退出码 0）。

用法: python3 tools/print-run-selftest.py
退出码 0=全过 1=有败项
"""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, "print-run.py")
SCORE = "/home/j/openclaw-workspaces/print/scores/files/贝多芬 钢琴谱全集/致爱丽丝.pdf"


def make_blank_pdf(path):
    from PIL import Image
    Image.new("L", (2480, 3508), 255).save(path, "PDF")


def run(cmd):
    r = subprocess.run([sys.executable, RUN] + cmd, capture_output=True, text=True, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    tmp = tempfile.mkdtemp(prefix="print-run-selftest-")
    blank = os.path.join(tmp, "blank-selftest.pdf")
    make_blank_pdf(blank)
    ok = True

    rc, out = run(["--dry", "--paper", "a4", "--", blank])
    hit = (rc == 3 and "白页预检不通过" in out)
    print(("PASS" if hit else "FAIL") + " A 纯白 PDF 被拦 (rc=%d)" % rc)
    if not hit:
        print(out[-600:]); ok = False

    rc, out = run(["--dry", "--paper", "a4", "--", SCORE])
    passed = (rc == 0)
    print(("PASS" if passed else "FAIL") + " B 致爱丽丝 通过 (rc=%d)" % rc)
    if not passed:
        print(out[-600:]); ok = False

    rc, out = run(["--dry", "--no-blank-guard", "--paper", "a4", "--", blank])
    bypass = (rc == 0)
    print(("PASS" if bypass else "FAIL") + " C --no-blank-guard 放行 (rc=%d)" % rc)
    if not bypass:
        print(out[-600:]); ok = False

    print("RESULT:", "ALL PASS" if ok else "HAS FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
