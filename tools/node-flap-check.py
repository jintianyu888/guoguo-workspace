#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""node-flap-check.py — 检测网关节点“同名多实例/反复重连”
用法: python3 tools/node-flap-check.py [--quiet]
判据: 最近 60 分钟内同一节点名 client connected 次数 > 20，或出现 >=2 个版本号交替。
动作: 写 state/work/node-flap.json，首次触发推飞书（同一节点每小时最多 1 条）。
"""
import re,json,os,time,glob,subprocess,sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from msgfmt import render
WS='/home/j/.openclaw/workspace'
LOG_DIR=os.path.expanduser('~/.openclaw/logs')
STATE=os.path.join(WS,'state/work/node-flap.json')
WIN=3600
THRESH=20

def parse():
    now=time.time()
    res={}
    for f in sorted(glob.glob(os.path.join(LOG_DIR,'openclaw-*.log')))[-2:]:
        try: fh=open(f,errors='ignore')
        except: continue
        for line in fh:
            if 'client connected' not in line or 'name=' not in line or 'client=node-host' not in line: continue
            m=re.search(r'name=([\w.\-]+)', line)
            t=re.search(r'"time":"([^"]+)"', line)
            v=re.search(r'version=([0-9.]+)', line)
            if not (m and t): continue
            try:
                ts=time.mktime(time.strptime(t.group(1)[:19],'%Y-%m-%dT%H:%M:%S'))
            except: continue
            if now-ts>WIN: continue
            d=res.setdefault(m.group(1),{'count':0,'versions':{}})
            d['count']+=1
            if v: d['versions'][v.group(1)]=d['versions'].get(v.group(1),0)+1
    return res

def main():
    quiet='--quiet' in sys.argv
    data=parse()
    bad=[]
    for name,d in data.items():
        # 2026-12-09：版本号变化本身不是故障——升级重启必然出现 11.3/12.5 交替。
        # 只有「重连次数过多」或「同一时刻并存多个实例」才算问题；
        # 版本变化只在重连 >=6 次时作为附带线索。
        if d['count']>THRESH or (len(d['versions'])>1 and d['count']>=6):
            bad.append({'name':name,'count':d['count'],'versions':d['versions'],
                        'upgrade_only': len(d['versions'])>1 and d['count']<THRESH})
    out={'at':time.strftime('%Y-%m-%dT%H:%M:%S'),'bad':bad,'all':{k:v['count'] for k,v in data.items()}}
    os.makedirs(os.path.dirname(STATE),exist_ok=True)
    json.dump(out,open(STATE,'w'),ensure_ascii=False,indent=1)
    if not bad:
        print('NODE_FLAP_OK')
        return 0
    # 节流：同一节点名每小时最多推 1 次
    last={}
    try:
        last=json.load(open(STATE+'.notified'))
    except: pass
    msg=[]
    for b in bad:
        if time.time()-last.get(b['name'],0)<3600: continue
        last[b['name']]=time.time()
        vs='/'.join(f"{v}×{c}" for v,c in b['versions'].items())
        msg.append(render('alert', f"{b['name']} 一小时内掉线重连 {b['count']} 次", [f"版本分布 {vs}", "连接不稳：先查是同名双实例互踢还是网络抖动，处理完回报后复核"], source='python3·node-flap-check', owner='main'))
    json.dump(last,open(STATE+'.notified','w'))
    for b in bad:
        print(f"BAD {b['name']} count={b['count']} versions={b['versions']}")
    if msg and not quiet:
        try:
            subprocess.run(['bash',os.path.join(WS,'tools/notify.sh'),'\n'.join(msg)],timeout=30)
        except Exception as e:
            print('notify_fail',e)
    return 1

if __name__=='__main__':
    sys.exit(main())
