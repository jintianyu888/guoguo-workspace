#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""translate-zh.py — 把英文条目译成中文（2026-12-24 主公令：升级播报不许再出英文）

用法：translate-zh.py [--model deepseek-flash] < 英文文本（每条一行）
规则：技术更新说明语气；保留 #issue 号、@用户名、版本号、代码标识；带 SHA1 缓存；失败原样返回。
引擎：DeepSeek API（与网关同一份 key，从 openclaw.json 读取，不落明文）；单条短、成本可忽略。
"""
import sys, os, json, hashlib, urllib.request

CACHE = "/home/j/.openclaw/workspace/state/work/changelog-zh.json"
CFG = os.path.expanduser("~/.openclaw/openclaw.json")

def load_cache():
    try:
        return json.load(open(CACHE, encoding="utf-8"))
    except Exception:
        return {}

def save_cache(c):
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        tmp = CACHE + ".tmp"
        json.dump(c, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        os.replace(tmp, CACHE)
    except Exception:
        pass

def ds_conf():
    c = json.load(open(CFG, encoding="utf-8"))
    d = c.get("models", {}).get("providers", {}).get("deepseek", {})
    ak = d.get("apiKey", "")
    if isinstance(ak, dict):
        ak = ak.get("value", "")
    if not str(ak).startswith("sk-"):
        # store 引用：按 id 只读取（同 model-probe.py 做法；不打印、不落明文）
        import sqlite3
        sid = ak.get("id") if isinstance(ak, dict) else "DEEPSEEK_API_KEY"
        try:
            con = sqlite3.connect("file:%s?mode=ro" % os.path.expanduser("~/.openclaw/state/openclaw.sqlite"), uri=True)
            row = con.execute("select value from secret_store_entries where name=?", (sid,)).fetchone()
            ak = row[0] if row else ""
        except Exception:
            ak = ""
    return (d.get("baseUrl") or "https://api.deepseek.com").rstrip("/"), str(ak)

def ask(model, lines):
    base, key = ds_conf()
    if not key:
        raise RuntimeError("no deepseek key")
    prompt = ("把下面 {n} 条英文产品更新说明译成简体中文。要求：技术更新说明语气；保留 #issue 号、@用户名、版本号、代码英文标识；"
              "每条输出一行，以原序号+') '开头，只输出译文，不要解释。\n\n").format(n=len(lines))
    for i, l in enumerate(lines, 1):
        prompt += f"{i}) {l}\n"
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0, "stream": False}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    r = urllib.request.urlopen(req, timeout=120)
    d = json.load(r)
    return d["choices"][0]["message"]["content"]

def main():
    model = "deepseek-flash"
    args = sys.argv[1:]
    if "--model" in args:
        model = args[args.index("--model") + 1]
    lines = [l.rstrip("\n") for l in sys.stdin if l.strip()]
    if not lines:
        return 0
    cache = load_cache()
    out = [None] * len(lines)
    todo = []
    for i, l in enumerate(lines):
        k = hashlib.sha1(l.encode("utf-8")).hexdigest()
        if k in cache and cache[k]:
            out[i] = cache[k]
        else:
            todo.append((i, l, k))
    if todo:
        try:
            resp = ask(model, [t[1] for t in todo])
            got = {}
            for ln in resp.splitlines():
                ln = ln.strip()
                if ln[:1].isdigit() and ")" in ln[:4]:
                    num, rest = ln.split(")", 1)
                    try:
                        got[int(num.strip())] = rest.strip()
                    except Exception:
                        pass
            for j, (i, l, k) in enumerate(todo, 1):
                tr = (got.get(j, "") or "").strip()
                if tr:
                    out[i] = tr
                    cache[k] = tr
        except Exception as e:
            print(f"translate-zh: 翻译失败（{e}），原样输出", file=sys.stderr)
        for i, l, k in todo:
            if not out[i]:
                out[i] = l
        save_cache(cache)
    for l in out:
        print(l)
    return 0

if __name__ == "__main__":
    sys.exit(main())
