#!/usr/bin/env python3
# douyin-ies.py — 抖音视频下载「主路」：iesdouyin 分享页 _ROUTER_DATA 解析（不依赖浏览器）
# 用法: douyin-ies.py <抖音链接或视频ID> <输出.mp4>
# 成功: exit 0 并打印摘要 JSON；失败: exit != 0
# 说明: 2026-12-17 实测 urllib 下载 douyinvod CDN 会挂起，统一改用 curl 子进程（42MB/5s）
import json, re, subprocess, sys, tempfile, os

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def curl(url, out, timeout=60):
    """curl -sL 下载到 out，返回 (final_url, http_code)"""
    p = subprocess.run(
        ["curl", "-sL", "--max-time", str(timeout), "-A", UA,
         "-e", "https://www.douyin.com/", "-o", out,
         "-w", "%{http_code} %{url_effective}", url],
        capture_output=True, text=True
    )
    w = (p.stdout or "").strip()
    parts = w.split(" ", 1)
    code = int(parts[0]) if parts and parts[0].isdigit() else 0
    final = parts[1] if len(parts) > 1 else ""
    return final, code, p.returncode


def extract_router_json(html):
    i = html.find("window._ROUTER_DATA")
    if i < 0:
        return None
    j = html.find("{", i)
    if j < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for k in range(j, len(html)):
        c = html[k]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(html[j:k + 1])
                    except Exception:
                        return None
    return None


def find_item(d):
    ld = (d or {}).get("loaderData") or {}
    for v in ld.values():
        if not isinstance(v, dict):
            continue
        vr = v.get("videoInfoRes")
        if isinstance(vr, dict):
            il = vr.get("item_list") or []
            if il:
                return il[0]
    for v in ld.values():
        if isinstance(v, dict) and isinstance(v.get("video"), dict) and (v["video"].get("play_addr") or {}).get("url_list"):
            return v
    return None


def candidates_from_item(it):
    v = it.get("video") or {}
    urls = []

    def add(u):
        if u and u not in urls:
            urls.append(u)

    br = v.get("bit_rate") or []
    if isinstance(br, list):
        for b in sorted(br, key=lambda x: (x.get("bit_rate") or 0), reverse=True):
            for u in (b.get("play_addr") or {}).get("url_list") or []:
                add(u)
    for u in (v.get("play_addr") or {}).get("url_list") or []:
        add(u)
    for u in (v.get("download_addr") or {}).get("url_list") or []:
        add(u)
    uri = (v.get("play_addr") or {}).get("uri")
    if uri:
        for ratio in ("1080p", "720p"):
            add("https://www.iesdouyin.com/aweme/v1/play/?video_id=%s&ratio=%s&line=0" % (uri, ratio))
    return urls


def looks_mp4(path):
    try:
        if os.path.getsize(path) <= 100000:
            return False
        with open(path, "rb") as f:
            head = f.read(64)
        return b"ftyp" in head
    except OSError:
        return False


def main():
    if len(sys.argv) < 3:
        print("用法: douyin-ies.py <抖音链接或视频ID> <输出.mp4>", file=sys.stderr)
        return 2
    src, out = sys.argv[1], sys.argv[2]

    tmp = tempfile.mktemp(suffix=".html")
    try:
        final, code, _ = curl(src, tmp, 30)
        html = open(tmp, "r", encoding="utf-8", errors="ignore").read()
        m = re.search(r"/(?:video|note)/(\d{10,20})", final) or re.search(r"/(?:video|note)/(\d{10,20})", html[:300000])
        aweme_id = m.group(1) if m else (src if re.fullmatch(r"\d{15,20}", src) else None)

        if "_ROUTER_DATA" not in html or "iesdouyin.com/share" not in final:
            if not aweme_id:
                print("❌ 解析不到 aweme id (final=%s)" % final, file=sys.stderr)
                return 3
            final, code, _ = curl("https://www.iesdouyin.com/share/video/%s/" % aweme_id, tmp, 30)
            html = open(tmp, "r", encoding="utf-8", errors="ignore").read()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    d = extract_router_json(html)
    it = find_item(d)
    if not it:
        print("❌ 分享页无 _ROUTER_DATA 视频数据（可能验证码）", file=sys.stderr)
        return 4

    desc = (it.get("desc") or "").strip().replace("\n", " ")
    author = ((it.get("author") or {}).get("nickname") or "").strip()
    dur = (it.get("video") or {}).get("duration") or 0
    urls = candidates_from_item(it)
    if not urls:
        print("❌ 没有可用播放地址", file=sys.stderr)
        return 5

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    err = ""
    for u in urls:
        _, code, rc = curl(u, out, 180)
        # rc=0 才算真正下完（28=超时/截断，必拒）
        if rc == 0 and code == 200 and looks_mp4(out):
            print(json.dumps({
                "ok": True, "file": out, "bytes": os.path.getsize(out),
                "desc": desc[:80], "author": author,
                "duration_ms": dur, "http": code, "src": u.split("?")[0],
            }, ensure_ascii=False))
            return 0
        err = "rc=%s http=%s size=%s" % (rc, code, os.path.getsize(out) if os.path.exists(out) else 0)
    print("❌ 候选地址均下载失败: %s" % err, file=sys.stderr)
    return 6


if __name__ == "__main__":
    sys.exit(main())
