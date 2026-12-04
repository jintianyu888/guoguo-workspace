#!/usr/bin/env python3
"""shadow-eval.py — 评审候选影子评测（2026-12-04 主公批准方案 A）

同一批真实评审任务，跑多个候选模型，机器可判三项：JSON 合法性 / 带证据比例 / 有效条目数；
另记延迟与 token。人工再看内容质量。零第三方依赖。

用法：
  python3 tools/shadow-eval.py                 # 跑全部候选 × 全部任务
  python3 tools/shadow-eval.py --cand glm54    # 只跑某候选
  python3 tools/shadow-eval.py --limit 1       # 只跑前 N 个任务
输出：state/eval/shadow-<ts>.md / .json
"""
import argparse, json, os, re, sqlite3, ssl, sys, time, urllib.request
from datetime import datetime

W = '/home/j/.openclaw/workspace'
DB = '/home/j/.openclaw/state/openclaw.sqlite'
CANDS = os.path.join(W, 'state/eval/candidates.json')
TASKS = os.path.join(W, 'state/eval/tasks.jsonl')
OUTD = os.path.join(W, 'state/eval')

PROMPT = ('你是严格的技术评审。只输出 JSON 数组，不要任何解释文字。每人条对象字段：'
          'severity(P0/P1/P2), claim(一句话), evidence(必须是 file:line 或 cmd:实际输出), '
          'kill_test(能证伪这条意见的命令), fix(具体改法)。'
          '不许写"建议加强"这类空泛意见；找不到证据就少写几条。任务如下：\n\n')


def secret(name):
    try:
        con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
        r = con.execute('select value from secret_store_entries where name=? and deleted_at_ms is null '
                        'order by updated_at_ms desc limit 1', (name,)).fetchone()
        return r[0] if r else None
    except Exception:
        return None


def plain_key(provider):
    try:
        c = json.load(open('/home/j/.openclaw/openclaw.json'))['models']['providers']
        k = c.get(provider, {}).get('apiKey')
        return k if isinstance(k, str) else None
    except Exception:
        return None


def call(cand, prompt):
    key = secret(cand.get('secret', '')) or plain_key(cand.get('provider', ''))
    if not key:
        raise RuntimeError('缺少密钥 ' + str(cand.get('secret')))
    body = {'model': cand['model'], 'max_tokens': cand.get('max_tokens', 3000), 'temperature': 0.2,
            'messages': [{'role': 'user', 'content': prompt}]}
    if cand.get('kind') == 'anthropic':
        req = urllib.request.Request(cand['url'], data=json.dumps(body).encode(),
                                     headers={'x-api-key': key, 'anthropic-version': '2023-06-01',
                                              'content-type': 'application/json'}, method='POST')
    else:
        req = urllib.request.Request(cand['url'], data=json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer ' + key,
                                              'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=180, context=ssl.create_default_context()) as r:
        raw = r.read().decode('utf-8', 'ignore')
    j = json.loads(raw)
    if cand.get('kind') == 'anthropic':
        parts = j.get('content') or []
        txt = ''.join(p.get('text', '') for p in parts if isinstance(p, dict))
    else:
        txt = (j.get('choices', [{}])[0].get('message', {}) or {}).get('content', '')
    usage = j.get('usage', {})
    usage['finish'] = (j.get('choices', [{}])[0] or {}).get('finish_reason', '')
    return txt.strip(), usage


def parse_items(txt):
    s = txt.strip()
    s = re.sub(r'^```(?:json)?', '', s).strip()
    s = re.sub(r'```$', '', s).strip()
    m = re.search(r'\[.*\]', s, re.S)
    if m:
        try:
            v = json.loads(m.group(0))
            if isinstance(v, list):
                return v
        except Exception:
            pass
    # 容错：逐个抽 {..} 对象（模型被 max_tokens 截断时仍能评估）
    objs, depth, start = [], 0, None
    for i, ch in enumerate(s):
        if ch == '{':
            if depth == 0:
                start = i
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    o = json.loads(s[start:i+1])
                    if isinstance(o, dict):
                        objs.append(o)
                except Exception:
                    pass
                start = None
    return objs or None


def score(items):
    if items is None:
        return {'json_ok': 0, 'n': 0, 'evidenced': 0, 'ratio': 0.0}
    n = len(items)
    ev = 0
    for it in items:
        e = str(it.get('evidence', ''))
        if re.search(r'[\w./-]+\.(sh|py|json|md):\d+', e) or e.strip().lower().startswith('cmd:'):
            ev += 1
    return {'json_ok': 1, 'n': n, 'evidenced': ev, 'ratio': round(ev / n, 2) if n else 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cand', default='')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    cands = [c for c in json.load(open(CANDS))['candidates'] if not c.get('disabled') and (not a.cand or c['id'] == a.cand)]
    tasks = [json.loads(l) for l in open(TASKS, encoding='utf-8') if l.strip()]
    if a.limit:
        tasks = tasks[:a.limit]
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    rows, detail = [], []
    for c in cands:
        agg = {'json_ok': 0, 'n': 0, 'evidenced': 0, 'lat': [], 'tok': 0, 'err': 0}
        for t in tasks:
            p = PROMPT + t['prompt']
            for fp in t.get('files', []):
                try:
                    body = open(os.path.join(W, fp), encoding='utf-8').read()[:6000]
                    p += '\n\n### ' + fp + '\n```\n' + body + '\n```'
                except Exception as e:
                    p += '\n\n### ' + fp + ' (读不到: ' + str(e)[:60] + ')'

            t0 = time.time()
            try:
                txt, usage = call(c, p)
                lat = round(time.time() - t0, 1)
                sc = score(parse_items(txt))
                tok = int(usage.get('total_tokens') or 0)
                agg['json_ok'] += sc['json_ok']
                agg['n'] += sc['n']
                agg['evidenced'] += sc['evidenced']
                agg['lat'].append(lat)
                agg['tok'] += tok
                detail.append({'cand': c['id'], 'task': t['id'], 'finish': usage.get('finish',''), 'score': sc, 'lat': lat,
                               'tokens': tok, 'raw': txt[:4000]})
                print('  %-14s %-18s json=%d n=%-2d ev=%-2d %ss %stok' % (
                    c['id'], t['id'], sc['json_ok'], sc['n'], sc['evidenced'], lat, tok))
            except Exception as e:
                agg['err'] += 1
                detail.append({'cand': c['id'], 'task': t['id'], 'error': str(e)[:300]})
                print('  %-14s %-18s ERROR %s' % (c['id'], t['id'], str(e)[:80]))
        lat = agg['lat']
        rows.append({'cand': c['id'], 'tasks': len(tasks), 'json_ok': agg['json_ok'],
                     'items': agg['n'], 'evidenced': agg['evidenced'],
                     'ratio': round(agg['evidenced'] / agg['n'], 2) if agg['n'] else 0.0,
                     'avg_lat': round(sum(lat) / len(lat), 1) if lat else 0,
                     'tokens': agg['tok'], 'err': agg['err']})
    os.makedirs(OUTD, exist_ok=True)
    md = os.path.join(OUTD, 'shadow-%s.md' % ts)
    js = os.path.join(OUTD, 'shadow-%s.json' % ts)
    with open(md, 'w', encoding='utf-8') as f:
        f.write('# 评审候选影子评测 %s\n\n' % ts)
        f.write('任务数 %d｜候选 %d\n\n' % (len(tasks), len(cands)))
        for r in rows:
            f.write('- %s：JSON 合法 %d/%d，有效意见 %d 条，带证据 %d 条（%d%%），平均 %ss，%s tok，错误 %d\n' % (
                r['cand'], r['json_ok'], r['tasks'], r['items'], r['evidenced'],
                int(r['ratio'] * 100), r['avg_lat'], r['tokens'], r['err']))
        f.write('\n## 明细\n\n')
        for d in detail:
            if 'error' in d:
                f.write('- %s / %s：ERROR %s\n' % (d['cand'], d['task'], d['error']))
            else:
                f.write('- %s / %s：%s\n' % (d['cand'], d['task'], json.dumps(d['score'], ensure_ascii=False)))
    json.dump({'ts': ts, 'rows': rows, 'detail': detail}, open(js, 'w'), ensure_ascii=False, indent=1)
    print('报告：' + md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
