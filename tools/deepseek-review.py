#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deepseek-review.py — 用 DeepSeek（默认 deepseek-flash）做一次性评审
用法: deepseek-review.py --name panel --prompt-file /tmp/p.txt [--model deepseek-flash] [--max-tokens 8000]
输出: state/work/deepseek-review-<name>.md
"""
import argparse, json, os, sqlite3, sys, time, urllib.request, datetime

W = "/home/j/.openclaw/workspace"
DB = "/home/j/.openclaw/state/openclaw.sqlite"
URL = "https://api.deepseek.com/chat/completions"


def secret_exact(sid):
    try:
        c = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
        row = c.execute("select value from secret_store_entries where name=?", (sid,)).fetchone()
        return row[0] if row else None
    except Exception:
        return None


def ds_key():
    try:
        cfg = json.load(open("/home/j/.openclaw/openclaw.json", encoding="utf-8"))
        k = ((cfg.get("models") or {}).get("providers") or {}).get("deepseek", {}).get("apiKey") or {}
        sid = k.get("id") if isinstance(k, dict) else None
        if sid:
            v = secret_exact(sid)
            if v:
                return v
    except Exception:
        pass
    return secret_exact("DEEPSEEK_API_KEY")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--max-tokens", type=int, default=8000)
    a = ap.parse_args()
    prompt = open(a.prompt_file, encoding="utf-8").read()
    key = ds_key()
    if not key:
        print("ERR 无 DeepSeek key")
        return 1
    body = {"model": a.model, "max_tokens": a.max_tokens, "messages": [
        {"role": "system", "content": "你是资深代码审查员。用中文回答，结论先行，按严重度排序列出发现；每条给文件名/行号区间、问题、证据、最小修复建议。不要复述已知问题，除非指出它仍未修。"},
        {"role": "user", "content": prompt}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    t0 = time.time()
    for i in range(3):
        try:
            r = urllib.request.urlopen(req, timeout=300)
            raw = r.read().decode("utf-8", "ignore")
            d = json.loads(raw)
            ch = (d.get("choices") or [{}])[0]
            txt = ((ch.get("message") or {}).get("content") or "")
            try:
                open(os.path.join(W, "state/work/deepseek-review-%s.raw.json" % a.name), "w", encoding="utf-8").write(raw[:200000])
            except Exception:
                pass
            if not txt:
                print("WARN empty content; finish=%s usage=%s" % (ch.get("finish_reason"), json.dumps(d.get("usage"))[:200]))
            out = os.path.join(W, "state/work/deepseek-review-%s.md" % a.name)
            with open(out, "w", encoding="utf-8") as f:
                f.write("# DeepSeek 评审 %s（%s，%s）\n\n" % (a.name, a.model, datetime.datetime.now().strftime("%F %T")))
                f.write(txt + "\n")
            print("OK %s bytes=%d %.1fs" % (out, len(txt), time.time() - t0))
            return 0
        except Exception as e:
            print("attempt %d fail: %s" % (i + 1, str(e)[:200]))
            time.sleep(5)
    return 1


if __name__ == "__main__":
    sys.exit(main())
