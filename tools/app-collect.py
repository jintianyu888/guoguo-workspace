#!/usr/bin/env python3
# app-collect.py - 自动归集：扫描 果盘/应用/_incoming，把做好的 App 发布进果盘
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

APP_ROOT = os.environ.get('GUOPAN_APP_ROOT', '/mnt/d/果盘/应用')
INCOMING = os.path.join(APP_ROOT, '_incoming')
PUBLISHED = os.path.join(APP_ROOT, '_published')
PUB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app-publish.py')
LOG = os.environ.get('APP_COLLECT_LOG', '/home/j/.openclaw/workspace/state/work/app-collect.log')


def log(msg):
    line = '%s %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def slug(s):
    s = re.sub(r'[^A-Za-z0-9_-]+', '-', s).strip('-').lower()
    return s or ('app-' + time.strftime('%m%d%H%M'))


def zip_names(zp):
    out = []
    with zipfile.ZipFile(zp) as z:
        for i in z.infolist():
            n = i.filename
            if not (i.flag_bits & 0x800):
                try:
                    raw = n.encode('cp437')
                    for enc in ('utf-8', 'gbk'):
                        try:
                            n = raw.decode(enc)
                            break
                        except Exception:
                            continue
                except Exception:
                    pass
            out.append(n.replace('\\', '/'))
    return out


def guess_version(name):
    m = re.search(r'[_-]v?(\d+\.\d+\.\d+)', name)
    return m.group(1) if m else '1.0.0'


def collect_dir(d):
    meta = {}
    mf = os.path.join(d, 'app.json')
    if os.path.isfile(mf):
        try:
            meta = json.load(open(mf, encoding='utf-8'))
        except Exception as e:
            log('bad app.json in %s: %s' % (d, e))
    files = [os.path.join(d, f) for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
    zips = [f for f in files if f.lower().endswith('.zip')]
    exes = [f for f in files if f.lower().endswith('.exe')]
    pngs = [f for f in files if f.lower().endswith('.png')]
    pkg = meta.get('package')
    if pkg:
        pkg = os.path.join(d, os.path.basename(pkg))
    elif zips:
        pkg = zips[0]
    elif exes:
        pkg = exes[0]
    else:
        return None, 'no package (.zip/.exe)'

    label = meta.get('name') or os.path.basename(os.path.normpath(d))
    app_id = meta.get('id') or slug(meta.get('name') or os.path.basename(os.path.normpath(d)))
    version = str(meta.get('version') or guess_version(os.path.basename(pkg)))
    entry = meta.get('entry') or ''
    if not entry:
        if pkg.lower().endswith('.zip'):
            names = [n for n in zip_names(pkg) if n.lower().endswith('.exe')]
            if names:
                top = sorted(names, key=lambda n: (n.count('/'), len(n)))[0]
                entry = top
        else:
            entry = os.path.basename(pkg)
    icon = meta.get('icon')
    if icon:
        icon = os.path.join(d, os.path.basename(icon))
    elif pngs:
        icon = sorted(pngs, key=lambda p: os.path.getsize(p), reverse=True)[0]

    args = [sys.executable, PUB, '--id', app_id, '--name', label, '--version', version,
            '--package', pkg, '--entry', entry]
    if meta.get('desc'):
        args += ['--desc', str(meta['desc'])]
    if icon:
        args += ['--icon', icon]
    if meta.get('accent'):
        args += ['--accent', str(meta['accent'])]
    if meta.get('kind'):
        args += ['--kind', str(meta['kind'])]
    pr = subprocess.run(args, capture_output=True, text=True)
    if pr.returncode != 0:
        return None, (pr.stderr or pr.stdout or 'publish failed').strip()[:500]
    return app_id, None


def main():
    os.makedirs(INCOMING, exist_ok=True)
    os.makedirs(PUBLISHED, exist_ok=True)
    did = 0
    for name in sorted(os.listdir(INCOMING)):
        if name.startswith('.'):
            continue
        d = os.path.join(INCOMING, name)
        if not os.path.isdir(d):
            if name.lower().endswith(('.zip', '.exe')):
                tmp = os.path.join(INCOMING, '_single-' + time.strftime('%H%M%S'))
                os.makedirs(tmp, exist_ok=True)
                shutil.move(d, os.path.join(tmp, name))
                d = tmp
            else:
                continue
        app_id, err = collect_dir(d)
        if err:
            log('SKIP %s: %s' % (name, err))
            continue
        dest = os.path.join(PUBLISHED, time.strftime('%Y%m%d-%H%M%S') + '-' + app_id)
        shutil.move(d, dest)
        log('PUBLISHED %s -> %s' % (app_id, dest))
        did += 1
    if did == 0:
        log('nothing to collect')
    return 0


if __name__ == '__main__':
    sys.exit(main())
