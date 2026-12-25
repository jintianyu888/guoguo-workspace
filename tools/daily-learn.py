#!/usr/bin/env python3
"""daily-learn.py — 每日学新（零 token 抓候选）
抓 GitHub Trending(日/周) + Hacker News RSS，按我们领域关键词打分，写 state/work/learn/YYYYMMDD.md。
用法: python3 tools/daily-learn.py [--top 20] [--days 1]
日审A 里跑本脚本 → 人工/大模型从中挑 1 个候选实际试一次 → 记 state/work/scan/main.jsonl。
"""
import re, sys, json, datetime, subprocess, pathlib, html

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'state' / 'work' / 'learn'
UA = {'User-Agent': 'Mozilla/5.0'}
KW = ['music','audio','tts','speech','voice','whisper','video','ffmpeg','mp3','spotify','yt-dlp','download',
      'ocr','pdf','image','vision','3d','print','slicer','cad','backup','sync','dedup','disk','nas','windows','wsl',
      'agent','llm','ollama','mcp','skill','prompt','rag','knowledge','note','translate','scrape','crawl','browser',
      'automation','workflow','cron','cli','terminal','monitor','security','self-host','api','openai','deepseek','gemini','qwen']

def fetch(url, timeout=25):
    last = ''
    for attempt in (1, 2):
        r = subprocess.run(['curl', '-sS', '-m', str(timeout), '-A', UA['User-Agent'], url],
                           capture_output=True, timeout=timeout + 10)
        if r.returncode == 0 and len(r.stdout) > 5000:
            return r.stdout.decode('utf-8', 'ignore')
        last = (r.stderr.decode('utf-8', 'ignore')[:200] or 'short:' + str(len(r.stdout)))
    raise RuntimeError(last)

def gh_trending(since='daily'):
    h = fetch('https://github.com/trending?since=' + since)
    arts = re.findall(r'<article class="Box-row".*?</article>', h, re.S)
    out = []
    for a in arts:
        m = re.search(r'href="/([^"?]+)"', a)
        d = re.search(r'<p class="col-9[^"]*">\s*(.*?)\s*</p>', a, re.S)
        if not m: continue
        repo = m.group(1)
        desc = html.unescape(re.sub('<[^>]+>', '', d.group(1))).strip() if d else ''
        out.append({'src': 'gh-trending-' + since, 'name': repo, 'desc': desc[:200], 'url': 'https://github.com/' + repo})
    return out

def hn_rss():
    try:
        t = fetch('https://news.ycombinator.com/rss', timeout=15)
    except Exception as e:
        return []
    items = re.findall(r'<item>(.*?)</item>', t, re.S)[:60]
    out = []
    for it in items:
        ti = re.search(r'<title>(.*?)</title>', it, re.S)
        lk = re.search(r'<link>(.*?)</link>', it, re.S)
        if not ti or not lk: continue
        title = html.unescape(ti.group(1)).strip()
        out.append({'src': 'hn', 'name': title[:120], 'desc': '', 'url': lk.group(1).strip()})
    return out

def score(x):
    s = ' '.join([x['name'], x['desc']]).lower()
    return sum(1 for k in KW if k in s)

def main():
    top = 20
    if '--top' in sys.argv:
        top = int(sys.argv[sys.argv.index('--top') + 1])
    if '--random-gate' in sys.argv:
        # 主公 2026-12-25 令：不要定时抓。每天掷骰子，不是每天都学；门不过就退出 rc=3
        import random
        p = 0.6
        if '--p' in sys.argv: p = float(sys.argv[sys.argv.index('--p') + 1])
        if random.random() > p:
            print('random-gate: skip today'); sys.exit(3)
        print('random-gate: go')
    items = []
    for src, fn in (('daily', lambda: gh_trending('daily')), ('weekly', lambda: gh_trending('weekly')), ('hn', hn_rss)):
        try:
            items += fn()
        except Exception as e:
            print('[warn]', src, 'failed:', e)
    seen = set(); cand = []
    for x in items:
        k = x['url']
        if k in seen: continue
        seen.add(k)
        x['score'] = score(x)
        cand.append(x)
    cand.sort(key=lambda x: -x['score'])
    hits = [x for x in cand if x['score'] > 0][:top]
    rest = [x for x in cand if x['score'] == 0][:10]
    d = datetime.date.today().strftime('%Y%m%d')
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f'{d}.md'
    L = [f'# 每日学新候选 {d}', '', f'抓取: {len(items)} 条（gh daily/weekly + hn）；命中关键词 {len(hits)} 条', '']
    L += ['## 命中候选（按相关度）', '']
    for i, x in enumerate(hits, 1):
        L.append(f"{i}. [{x['score']}] {x['name']}（{x['src']}） — {x['desc'][:110]}")
        L.append(f"   {x['url']}")
    L += ['', '## 其余（仅看标题）', '']
    for x in rest:
        L.append(f"- {x['name']}（{x['src']}） {x['url']}")
    p.write_text('\n'.join(L) + '\n', encoding='utf-8')
    print(f'written {p}  hits={len(hits)}')
    for i, x in enumerate(hits[:10], 1):
        print(f"{i}. [{x['score']}] {x['name']} — {x['desc'][:90]}")

if __name__ == '__main__':
    main()
