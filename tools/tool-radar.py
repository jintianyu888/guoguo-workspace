#!/usr/bin/env python3
"""tool-radar.py — 外部工具雷达（零 token）
扫 HN + GitHub，按"对我们哪条线有用"打分，落候选清单与今日榜。
用法: python3 tools/tool-radar.py [--days N] [--top N]
输出: state/tool-radar/items.jsonl(累积去重) / state/tool-radar/today.md / last-run.json
"""
import json, os, sys, time, urllib.parse, urllib.request, datetime, math

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ST = os.path.join(WS, "state", "tool-radar")
os.makedirs(ST, exist_ok=True)

# 我们真正在做的线：命中即相关
LINES = {
    "local-inference": (3.0, ["inference", "llama.cpp", "gguf", "quantization", "ollama", "local llm", "vllm", "mlx"]),
    "llm-agent": (2.5, ["agent", "mcp", "tool calling", "rag", "prompt", "openai compatible"]),
    "speech": (2.0, ["tts", "asr", "speech", "whisper", "voice clone", "vad"]),
    "media": (2.0, ["ffmpeg", "video", "subtitle", "transcode", "image upscale", "comfyui", "diffusion"]),
    "print3d": (2.0, ["3d print", "slicer", "orcaslicer", "stl", "bambu", "gcode", "cad"]),
    "data-ops": (1.5, ["backup", "dedupe", "rsync", "sqlite", "observability", "monitoring", "zfs", "btrfs"]),
    "devtools": (1.0, ["cli", "tui", "debugger", "profiler", "linter", "codegen"]),
}
NOISE = ["crypto", "airdrop", "token sale", "nft", "betting", "casino", "seo", "dating"]

def get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "oc-tool-radar/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def score(text):
    t = text.lower()
    pts, lines = 0.0, []
    for name, (w, kws) in LINES.items():
        hit = sum(1 for k in kws if k in t)
        if hit:
            pts += w * min(hit, 3) / 3 * 1.0 + (w * 0.4 if hit else 0)
            lines.append(name)
    if any(n in t for n in NOISE):
        pts -= 5
    return round(pts, 2), lines

def fetch_hn(days):
    since = int(time.time()) - days * 86400
    seen, out = set(), []
    for q in ["local llm inference", "self-hosted agent", "ffmpeg alternative", "3d printing tool", "speech recognition offline", "sqlite backup tool"]:
        u = ("https://hn.algolia.com/api/v1/search?query=" + urllib.parse.quote(q)
             + f"&tags=story&numericFilters=created_at_i>{since},points>20&hitsPerPage=15")
        try:
            d = get(u)
        except Exception as e:
            out.append({"err": str(e), "src": "hn"})
            continue
        for h in d.get("hits", []):
            url = h.get("url") or ("https://news.ycombinator.com/item?id=" + str(h.get("objectID")))
            if url in seen:
                continue
            seen.add(url)
            out.append({"src": "hn", "title": h.get("title") or "", "url": url,
                        "points": h.get("points") or 0, "at": h.get("created_at")})
    return out

def fetch_gh(days):
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    out = []
    queries = [
        "llm inference in:name,description,readme stars:>300",
        "ai agent framework in:name,description stars:>300",
        "3d printing in:name,description,readme stars:>200",
        "speech recognition in:name,description,readme stars:>300",
        "video processing in:name,description,readme stars:>500",
    ]
    for q in queries:
        u = ("https://api.github.com/search/repositories?q=" + urllib.parse.quote(q)
             + f"&sort=updated&order=desc&per_page=10")
        try:
            d = get(u)
        except Exception as e:
            out.append({"err": str(e), "src": "gh"})
            continue
        for r in d.get("items", []):
            out.append({"src": "gh", "title": r.get("full_name", ""), "url": r.get("html_url", ""),
                        "stars": r.get("stargazers_count") or 0,
                        "desc": (r.get("description") or "")[:200],
                        "pushed": r.get("pushed_at"), "license": (r.get("license") or {}).get("spdx_id")})
        time.sleep(1.5)
    return out

def main():
    days = 7; top = 12
    a = sys.argv[1:]
    for i, v in enumerate(a):
        if v == "--days" and i + 1 < len(a): days = int(a[i + 1])
        if v == "--top" and i + 1 < len(a): top = int(a[i + 1])
    raw = [x for x in fetch_hn(days) + fetch_gh(days) if "err" not in x]
    f = os.path.join(ST, "items.jsonl")
    known = set()
    if os.path.exists(f):
        for line in open(f, encoding="utf-8"):
            try: known.add(json.loads(line)["url"])
            except Exception: pass
    scored = []
    for it in raw:
        blob = " ".join(str(it.get(k, "")) for k in ("title", "desc"))
        p, lines = score(blob)
        if it.get("stars"):
            p += min(math.log10(max(it["stars"], 1)) - 2, 2.0)
        it["score"] = round(p, 2); it["lines"] = lines
        it["seen"] = datetime.datetime.now().isoformat(timespec="seconds")
        scored.append(it)
    new = [x for x in scored if x["url"] not in known and x["score"] > 0]
    new.sort(key=lambda x: -x["score"])
    with open(f, "a", encoding="utf-8") as fh:
        for x in scored:
            if x["url"] not in known:
                fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    md = os.path.join(ST, "today.md")
    with open(md, "w", encoding="utf-8") as fh:
        fh.write(f"# 工具雷达 {datetime.date.today()}（新候选 {len(new)} / 扫到 {len(scored)}）\n\n")
        for x in new[:top]:
            st = f"★{x.get('stars')}" if x.get("stars") else f"{x.get('points')}pts"
            fh.write(f"- [{x['score']}] {x['title']} ｜ {st} ｜ {','.join(x['lines']) or '-'}\n    {x['url']}\n")
        if not new:
            fh.write("- 今日无新候选\n")
    json.dump({"at": datetime.datetime.now().isoformat(timespec="seconds"), "new": len(new),
               "scanned": len(scored), "top": [x["url"] for x in new[:top]]},
              open(os.path.join(ST, "last-run.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"RADAR_OK new={len(new)} scanned={len(scored)} -> {md}")
    for x in new[:5]:
        print(f"  [{x['score']}] {x['title']} {x['url']}")

if __name__ == "__main__":
    main()
