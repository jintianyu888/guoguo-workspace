#!/usr/bin/env python3
"""检查所有 allowlist 管家是否都装了「通用只读工具集」（果果 2026-11-15 A 方案）。"""
import json,os,sys
CFG=os.path.expanduser('~/.openclaw/openclaw.json')
COMMON={'curl','wget','tar','unzip','xz','python3','git','ffmpeg','yt-dlp','7zz','rsync','pdftotext',
        'fetch-web.sh','proxy-env.sh','jq'}
d=json.load(open(CFG))
EXF=os.path.join(os.path.dirname(CFG),'workspace','state','work','allowlist-exempt.txt')
exempt={}
if os.path.exists(EXF):
    for ln in open(EXF,encoding='utf-8'):
        ln=ln.strip()
        if ln and not ln.startswith('#'):
            exempt[ln.split()[0]]=ln
bad=[]
for aid,e in (d.get('agents',{}).get('entries') or {}).items():
    ex=(e.get('tools',{}) or {}).get('exec') or {}
    if ex.get('mode')!='allowlist': continue
    if aid in exempt: continue
    have={os.path.basename(str(b)) for b in (ex.get('safeBins') or [])}
    lack=sorted(COMMON-have)
    if lack: bad.append((aid,lack))
if exempt:
    print('豁免 %d 个：%s' % (len(exempt), ','.join(sorted(exempt))))
if not bad:
    print('OK 通用工具集齐全')
    sys.exit(0)
for aid,lack in bad:
    print(f'{aid} 缺: {",".join(lack)}')
sys.exit(1)
