#!/usr/bin/env python3
# R78 空间预算闸门（2026-12-15）：policy 可读/新鲜、dry 可跑、无 P0、无急停残留
import json, sys, os, subprocess, time
from pathlib import Path
W = Path('/home/j/.openclaw/workspace')
fail = []
p = W / 'state/disk/policy.json'
try:
    pol = json.loads(p.read_text())
    if 'disks' not in pol or 'rules' not in pol: fail.append('policy.json 缺 disks/rules')
    age_d = (time.time() - p.stat().st_mtime) / 86400
    if age_d > 30: fail.append('policy.json %.0f 天未更新' % age_d)
except Exception as e:
    fail.append('policy.json 不可读: %s' % e)
if (W / 'state/disk/.freeze').exists(): fail.append('急停文件 .freeze 存在（空间清理处于冻结）')
try:
    r = subprocess.run([sys.executable, str(W / 'tools/space-policy.py')], capture_output=True, text=True, timeout=120)
    if r.returncode != 0: fail.append('space-policy.py dry rc=%d' % r.returncode)
except Exception as e:
    fail.append('space-policy.py dry 失败: %s' % e)
try:
    latest = json.loads((W / 'state/disk/latest.json').read_text())
    if time.time() - latest.get('ts', 0) > 86400 * 2: fail.append('space-audit latest 超过 2 天')
    p0 = [m for lv, m in latest.get('flags', []) if lv == 'P0']
    if p0: fail.append('P0 未处理: ' + '; '.join(p0))
except Exception as e:
    fail.append('latest.json 不可读: %s' % e)
if fail:
    print('RED ' + ' ｜ '.join(fail)); sys.exit(1)
print('GREEN 空间预算闸门正常')
