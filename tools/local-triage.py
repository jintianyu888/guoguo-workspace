#!/usr/bin/env python3
"""本地模型零 token 通知/告警归类（B 机 ollama）。

用法：
  python3 tools/local-triage.py                 # 最近 20 条 maint-notices
  python3 tools/local-triage.py --last 40 --json
  python3 tools/local-triage.py --model ornith-1.5:9b
说明：默认 mimo-v2.6:latest（实测 3.2s / 280 tok，分类准确）；thinking 模型必须 think:false，否则输出空。
"""
import argparse, json, sys, time, urllib.request

DEFAULT_BASE = "http://192.168.1.107:11434"
SRC = "/home/j/.openclaw/workspace/state/work/maint-notices.jsonl"


def load(last):
    rows = []
    try:
        with open(SRC, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        return []
    seen, out = set(), []
    for r in rows[-last * 3:]:
        key = (r.get("msg") or "")[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out[-last:]


def build_prompt(rows):
    txt = "\n".join(f"- {(r.get('msg') or '')[:110]}" for r in rows)
    return (
        f"下面是 {len(rows)} 条管家通知，请分两栏。只输出结果，不要思考过程。\n"
        "规则：\n"
        "1. 每条压到 30 字内，动词开头（如「修防火墙 8899 放行」「查备份连续失败」），删掉出处/归属/时间戳。\n"
        "2. 同类合并成一条并标 (xN)。\n"
        "3. 只是统计数字、进度百分比、天气、已恢复正常、未到点的，一律进【仅知会】。\n"
        "4. 需要人动手或可能丢数据/停服务/泄密的，进【需处理】。\n"
        "5. 开头写「已完成/正常」，但句中出现 ⚠️、OOM、失败、异常、告警、超阈值、疑似，仍进【需处理】。\n"
        "格式：\n【需处理】\n1. ...\n【仅知会】\n1. ...\n末行：今天必须处理 N 项。\n\n" + txt
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--model", default="mimo-v2.6:latest")
    ap.add_argument("--last", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows = load(a.last)
    if not rows:
        print("没有可归类的通知")
        return 1
    body = json.dumps({
        "model": a.model,
        "prompt": build_prompt(rows),
        "stream": False,
        "think": False,
        "options": {"num_predict": 900, "temperature": 0.2},
    }).encode()
    t0 = time.time()
    req = urllib.request.Request(a.base.rstrip("/") + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode())
    dt = round(time.time() - t0, 1)
    out = {"model": a.model, "items": len(rows), "seconds": dt, "text": d.get("response", "")}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"[{a.model} · {len(rows)} 条 · {dt}s]")
        print(out["text"].strip())
    return 0 if out["text"].strip() else 2


if __name__ == "__main__":
    sys.exit(main())
