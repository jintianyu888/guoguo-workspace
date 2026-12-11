#!/usr/bin/env python3
"""or-test.py - OpenRouter 试点调用（qwen/qwen4-35b-a3b）
用法: or-test.py text <提示词文件|-> [max_tokens]
      or-test.py image <图片路径> <提示词> [max_tokens]
输出: 原始 JSON 落 /tmp/or-<ts>.json，打印文本 + usage
"""
import base64, json, os, sqlite3, ssl, sys, time, urllib.request, datetime

DB = "/home/j/.openclaw/state/openclaw.sqlite"
URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = os.environ.get("OR_MODEL", "qwen/qwen4-35b-a3b")

def key():
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    r = con.execute("select value from secret_store_entries where name='OPENROUTER_API_KEY' and deleted_at_ms is null order by updated_at_ms desc limit 1").fetchone()
    return r[0] if r else None

def call(payload, timeout=600):
    hdr = {"Authorization": "Bearer " + key(), "Content-Type": "application/json"}
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=hdr, method="POST")
    ctx = ssl.create_default_context()
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read().decode()
    return json.loads(raw), round(time.time() - t0, 1), raw

def main():
    mode = sys.argv[1]
    if mode == "text":
        path = sys.argv[2]
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        mt = int(sys.argv[3]) if len(sys.argv) > 3 else 1200
        msgs = [{"role": "user", "content": text}]
    else:
        img = sys.argv[2]; prompt = sys.argv[3]
        mt = int(sys.argv[4]) if len(sys.argv) > 4 else 800
        b64 = base64.b64encode(open(img, "rb").read()).decode()
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
        ]}]
    payload = {"model": MODEL, "messages": msgs, "max_tokens": mt}
    prov = os.environ.get("OR_PROVIDER")
    if prov:
        payload["provider"] = {"order": [x for x in prov.split(",") if x], "allow_fallbacks": False}
    d, wall, raw = call(payload)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    open("/tmp/or-%s.json" % ts, "w", encoding="utf-8").write(raw)
    ch = (d.get("choices") or [{}])[0].get("message", {}).get("content", "")
    u = d.get("usage") or {}
    print("MODEL", d.get("model"))
    print("WALL", wall, "s")
    print("USAGE", json.dumps({k: u.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cost", "prompt_tokens_details", "completion_tokens_details")}, ensure_ascii=False))
    print("--- RESPONSE ---")
    print(ch)
    print("--- SAVED /tmp/or-%s.json ---" % ts)

main()
