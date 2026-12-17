#!/usr/bin/env python3
"""maint-daily-clear.py — 维护管家每日信息日清（2026-12-15 主公令）

用法:
  python3 tools/maint-daily-clear.py          生成今日清单（已存在则不覆盖）
  python3 tools/maint-daily-clear.py --check  今日清单存在且没有「待审」项才算过

规则：maint 当天自审 + 建议台账 P0，逐条给结论（已办 / 无需 / 卡点 / 待批），
不许把问题原样留着。
"""
import json, os, re, sys, datetime

W = "/home/j/.openclaw/workspace"
SRC = "/home/j/openclaw-workspaces/maint/state/self-review"
DATE = datetime.date.today().isoformat()
OUT = os.path.join(W, "state/work/maint-clear-%s.md" % DATE.replace("-", ""))


def gather():
    items = []
    f = os.path.join(SRC, "self-review-%s.md" % DATE)
    if os.path.exists(f):
        txt = open(f, encoding="utf-8", errors="replace").read().splitlines()
        sec = None
        for ln in txt:
            m = re.match(r"^\[(\d+)\]\s*(.+)", ln.strip())
            if m:
                sec = m.group(1)
                continue
            if sec in ("1", "4") and ln.strip().startswith("·"):
                items.append("自审[%s] %s" % (sec, ln.strip()[1:].strip()[:140]))
        # 资源水位 >=85%
        for ln in txt:
            if re.match(r"^(E:|D:|H:|/mnt/)", ln.strip()) and "%" in ln:
                try:
                    pct = int(re.search(r"(\d+)%", ln).group(1))
                except Exception:
                    continue
                if pct >= 85:
                    items.append("水位 %s" % ln.strip()[:120])
    else:
        items.append("自审文件缺失：%s" % f)
    # P0 未结建议
    p = os.path.join(W, "state/approvals/proposals.jsonl")
    if os.path.exists(p):
        for l in open(p, encoding="utf-8", errors="replace"):
            try:
                it = json.loads(l)
            except Exception:
                continue
            if it.get("status") == "new" and "P0" in json.dumps(it, ensure_ascii=False)[:200]:
                items.append("P0 %s %s｜%s" % (it.get("id"), it.get("domain", ""), (it.get("title") or it.get("text") or "")[:120]))
    return items


def main():
    chk = "--check" in sys.argv
    if chk:
        if not os.path.exists(OUT):
            print("FAIL 今天还没有 maintenance 日清清单：%s" % OUT)
            return 1
        body = open(OUT, encoding="utf-8").read()
        unresolved = [l for l in body.splitlines()
                      if l.strip().startswith("- [ ]")
                      or ("待审：" in l and "结论：" not in l)
                      or "结论：待审" in l]
        if unresolved:
            print("FAIL 清单里还有 %d 条未给结论：%s" % (len(unresolved), OUT))
            return 1
        print("OK 今日维护日清已做：%s" % OUT)
        return 0
    if os.path.exists(OUT):
        print("已存在：%s" % OUT)
        return 0
    items = gather()
    lines = ["# 维护管家每日信息日清 %s" % DATE, "",
             "> 来源：maint 自审 self-review-%s.md + 建议台账 P0" % DATE,
             "> 结论四选一：已办 / 无需 / 卡点 / 待批；每条都要写。", "",
             "## 一、待审项", ""]
    for it in items or ["（maint 今日无自审条目）"]:
        lines.append("- [ ] 待审：%s" % it)
    lines += ["", "## 二、今日结论", ""]
    open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("已生成：%s（%d 条待审）" % (OUT, len(items)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
