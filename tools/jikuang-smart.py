#!/usr/bin/env python3
# jikuang-smart.py - 用 smartctl 读磁盘温度/健康（NVMe 免管理员；SATA 需管理员）
import json, os, re, shutil, subprocess, time

SM = '/mnt/c/ProgramData/smartmontools/bin/smartctl.exe'
CACHE = '/home/j/.openclaw/workspace/state/jikuang/disk-smart.json'
TTL = 30


def run(args, timeout=20):
    try:
        r = subprocess.run([SM] + args, capture_output=True, text=True, timeout=timeout,
                           cwd='/mnt/c/ProgramData/smartmontools/bin')
        return r.stdout + r.stderr
    except Exception as e:
        return ''


def scan():
    out = []
    for line in run(['--scan']).splitlines():
        line = line.strip()
        if not line.startswith('/dev/'):
            continue
        parts = line.split()
        dev = parts[0]
        kind = ''
        if '-d' in parts:
            kind = parts[parts.index('-d') + 1]
        out.append((dev, kind))
    return out


def probe(dev, kind):
    txt = run(['-H', '-A', '-n', 'standby', dev])
    if not txt:
        return None
    item = {'dev': dev, 'bus': kind}
    m = re.search(r'overall-health self-assessment test result:\s*(\w+)', txt)
    if m:
        item['health'] = m.group(1)
    elif 'NVMe Log' in txt:
        item['health'] = 'PASSED' if 'Critical Warning:                   0x00' in txt else 'WARN'
    if 'missing admin rights' in txt:
        item['needAdmin'] = True
    m = re.search(r'^Temperature:\s*(\d+) Celsius', txt, re.M)
    if not m:
        m = re.search(r'194 Temperature_Celsius.*?-\s+(\d+)', txt)
    if m:
        item['temp'] = int(m.group(1))
    m = re.search(r'Percentage Used:\s*(\d+)%', txt)
    if m:
        item['usedPct'] = int(m.group(1))
    m = re.search(r'Power On Hours:\s*([\d,]+)', txt)
    if not m:
        m = re.search(r'9 Power_On_Hours\s+0x\w+\s+\d+\s+([\d,]+)', txt)
    if m:
        item['hours'] = int(m.group(1).replace(',', ''))
    m2 = re.search(r'9 Power_On_Hours\s+\S+\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+(\d+)', txt)
    if not item.get('hours') and m2:
        item['hours'] = int(m2.group(1))
    m3 = re.search(r'5 Reallocated_Sector_Ct\s+\S+\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+(\d+)', txt)
    if m3:
        item['realloc'] = int(m3.group(1))
    m = re.search(r'Reallocated_Sector_Ct\s+0x\w+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+(\d+)', txt)
    if m:
        item['realloc'] = int(m.group(1))
    return item


def collect():
    if not os.path.exists(SM):
        return []
    res = []
    for dev, kind in scan():
        it = probe(dev, kind)
        if it:
            res.append(it)
    return res


def get(force=False):
    try:
        st = os.stat(CACHE)
        if not force and time.time() - st.st_mtime < TTL:
            return json.load(open(CACHE, encoding='utf-8'))
    except Exception:
        pass
    data = {'at': time.time(), 'disks': collect()}
    try:
        tmp = CACHE + '.tmp'
        json.dump(data, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
        os.replace(tmp, CACHE)
    except Exception:
        pass
    return data


if __name__ == '__main__':
    d = get(force=True)
    print(json.dumps(d, ensure_ascii=False, indent=1))
