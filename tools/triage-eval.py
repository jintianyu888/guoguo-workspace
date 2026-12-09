#!/usr/bin/env python3
"""简报粗筛质量评测：本地模型 vs 人工标注（零 token 侧）。

用法: python3 tools/triage-eval.py [--models mimo-v2.6:latest,ornith-1.5:9b] [--last 24]
输出: 每组召回/误报/漏项，退出码 1 表示召回 <0.8 或误报 >3。
"""
import argparse, json, os, re, sys, time, urllib.request

BASE = os.environ.get("OLLAMA_BASE", "http://192.168.1.107:11434")
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "work", "maint-notices.jsonl")

# 2026-12-09 人工标注（P=需处理 / I=仅知会），按去重后顺序 1..24
LABELS = {
    1: "P", 6: "P", 7: "P", 9: "P", 10: "P", 17: "P",
    18: "P", 19: "P", 20: "P", 21: "P", 23: "P", 24: "P",
}
GROUPS = [[1], [6], [7], [9], [10], [17], [18, 19, 20, 21], [23], [24]]


def load(last):
    rows = []
    with open(LEDGER, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    seen, out = set(), []
    for r in rows[-last * 3:]:
        k = (r.get("msg") or "")[:60]
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out[-last:]


def prompt(rows):
    txt = "\n".join(f"{i}. {(r.get('msg') or '')[:120]}" for i, r in enumerate(rows, 1))
    return (
        f"共 {len(rows)} 条管家通知。判断每条要不要人今天动手（改配置/查故障/清数据/拍板=要；"
        "纯汇报进度、天气、已完成、未到点、恢复在线=不要）。\n"
        "注意：即使开头是「已完成/正常」，只要句中出现 ⚠️、OOM、失败、异常、告警、超阈值、疑似，一律算要。\n"
        '只输出 JSON，不要解释：{"todo":[序号,...],"info":[序号,...]}\n\n' + txt
    )


def ask(model, rows):
    body = json.dumps({
        "model": model, "prompt": prompt(rows), "stream": False, "think": False,
        "options": {"num_predict": 300, "temperature": 0},
    }).encode()
    req = urllib.request.Request(BASE.rstrip("/") + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=240) as r:
        d = json.loads(r.read().decode())
    return d.get("response", ""), time.time() - t0


def parse(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    return set(int(x) for x in d.get("todo", []) if isinstance(x, (int, str)) and str(x).isdigit())


def score(todo):
    hits, missed = 0, []
    for g in GROUPS:
        if todo & set(g):
            hits += 1
        else:
            missed.append(g[0])
    fp = sorted(i for i, lab in LABELS.items() if lab == "I" and i in todo)
    return hits / len(GROUPS), missed, fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="mimo-v2.6:latest,ornith-1.5:9b")
    ap.add_argument("--last", type=int, default=24)
    a = ap.parse_args()
    rows = load(a.last)
    worst = 0
    for model in [m.strip() for m in a.models.split(",") if m.strip()]:
        try:
            text, sec = ask(model, rows)
        except Exception as e:
            print(f"{model}: 调用失败 {e}")
            worst = 1
            continue
        todo = parse(text)
        if todo is None:
            print(f"{model}: 输出不是 JSON，原文前 120 字：{text[:120]!r}")
            worst = 1
            continue
        rec, missed, fp = score(todo)
        verdict = "PASS" if rec >= 0.8 and len(fp) <= 3 else "FAIL"
        print(f"{model}: 召回 {rec:.0%}（{sec:.1f}s） 误报 {len(fp)} → {verdict}")
        if missed:
            print(f"  漏项序号: {missed}")
        if fp:
            print(f"  误报序号: {fp}")
        if verdict == "FAIL":
            worst = 1
    return worst


if __name__ == "__main__":
    sys.exit(main())
