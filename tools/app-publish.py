#!/usr/bin/env python3
# app-publish.py - 把一个成品应用发布/更新到果盘应用目录（catalog + 图标 + 清单 + 校验）
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import zipfile

APP_ROOT = os.environ.get('GUOPAN_APP_ROOT', '/mnt/d/果盘/应用')
ICON_DIR = os.path.join(APP_ROOT, 'icons')
CATALOG = os.path.join(APP_ROOT, 'catalog.json')
MANIFEST = os.path.join(APP_ROOT, '清单.txt')


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load_catalog():
    try:
        with open(CATALOG, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'updated': '', 'base': '', 'apps': []}


def save_catalog(d):
    d['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    tmp = CATALOG + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CATALOG)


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


def build_zip(src, dest, entry_hint):
    """Package an exe or folder into a portable zip."""
    if src.lower().endswith('.zip'):
        shutil.copyfile(src, dest)
        return entry_hint
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
        if os.path.isdir(src):
            base = os.path.basename(os.path.normpath(src))
            for root, _, files in os.walk(src):
                for fn in files:
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, src)
                    z.write(fp, os.path.join(base, rel) if base else rel)
            return entry_hint or base
        z.write(src, os.path.basename(src))
        return os.path.basename(src)


def write_manifest():
    files = []
    for n in sorted(os.listdir(APP_ROOT)):
        p = os.path.join(APP_ROOT, n)
        if n in ('icons', '_incoming', '_published') or n.startswith('.'):
            continue
        if os.path.isfile(p) and n.lower().endswith(('.zip', '.exe', '.msi')):
            files.append((n, os.path.getsize(p), sha256(p)))
    lines = ['果盘应用目录', '下载后用果盘点图标安装；也可解压/双击。', '']
    for n, s, h in files:
        lines.append('- %s | %d bytes | sha256 %s' % (n, s, h))
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return len(files)



def make_placeholder_icon(text, path, accent):
    try:
        from PIL import Image, ImageDraw, ImageFont
        S = 512
        im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, S - 1, S - 1], radius=112, fill=accent)
        font = None
        for fp in ('/mnt/c/Windows/Fonts/msyhbd.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
            try:
                font = ImageFont.truetype(fp, 240)
                break
            except Exception:
                continue
        ch = (text or '?')[:1]
        if font is not None:
            bb = d.textbbox((0, 0), ch, font=font)
            d.text(((S - (bb[2] - bb[0])) / 2 - bb[0], (S - (bb[3] - bb[1])) / 2 - bb[1] - 10), ch, font=font, fill=(255, 255, 255))
        im.save(path)
        return True
    except Exception:
        return False

def publish(args):
    os.makedirs(ICON_DIR, exist_ok=True)
    cat = load_catalog()
    apps = cat.setdefault('apps', [])
    existing = next((a for a in apps if a.get('id') == args.id), None)
    name = args.name or (existing or {}).get('name') or args.id
    version = args.version or (existing or {}).get('version') or '1.0.0'
    pkg_name = args.package_name or ('%s_v%s_win64.zip' % (name, version))
    pkg_name = os.path.basename(pkg_name)
    dest = os.path.join(APP_ROOT, pkg_name)
    entry = args.entry or (existing or {}).get('entry', '')

    if args.package:
        src = os.path.abspath(args.package)
        if not os.path.exists(src):
            raise SystemExit('package not found: %s' % src)
        entry = build_zip(src, dest, entry)
    elif not os.path.isfile(dest):
        raise SystemExit('no package and no existing %s' % dest)

    icon_name = (existing or {}).get('icon', '')
    if args.icon:
        ip = os.path.abspath(args.icon)
        if not os.path.isfile(ip):
            raise SystemExit('icon not found: %s' % ip)
        icon_name = '%s.png' % args.id
        shutil.copyfile(ip, os.path.join(ICON_DIR, icon_name))
    if not icon_name:
        icon_name = '%s.png' % args.id
    icon_path = os.path.join(ICON_DIR, icon_name)
    if not os.path.isfile(icon_path):
        make_placeholder_icon(name, icon_path, args.accent or '#3ba7ff')

    rec = existing or {'id': args.id}
    rec.update({
        'id': args.id,
        'name': name,
        'version': version,
        'package': pkg_name,
        'size': os.path.getsize(dest),
        'sha256': sha256(dest),
        'entry': entry,
        'kind': args.kind or rec.get('kind') or 'portable',
        'desc': args.desc if args.desc is not None else rec.get('desc', ''),
        'platform': args.platform or rec.get('platform') or 'windows-x64',
        'icon': icon_name,
        'accent': args.accent or rec.get('accent') or '#3ba7ff',
        'order': rec.get('order') or (max([a.get('order', 0) for a in apps] or [0]) + 1),
    })
    if existing is None:
        apps.append(rec)
    else:
        existing.update(rec)
    save_catalog(cat)
    n = write_manifest()
    print(json.dumps({'ok': True, 'app': rec, 'manifest_files': n}, ensure_ascii=False, indent=2))


def check():
    problems = []
    cat = load_catalog()
    apps = cat.get('apps') or []
    if not apps:
        problems.append('catalog empty')
    for a in apps:
        if a.get('kind') == 'link':
            if not (a.get('url') or a.get('webUrl')):
                problems.append('%s: link without url' % a.get('id'))
            continue
        pkg = os.path.join(APP_ROOT, a.get('package', ''))
        if not os.path.isfile(pkg):
            problems.append('%s: package missing %s' % (a.get('id'), a.get('package')))
            continue
        if a.get('size') and os.path.getsize(pkg) != a.get('size'):
            problems.append('%s: size mismatch' % a.get('id'))
        if a.get('sha256'):
            got = sha256(pkg)
            if got.lower() != a['sha256'].lower():
                problems.append('%s: sha256 mismatch' % a.get('id'))
        icon = a.get('icon')
        if icon and not os.path.isfile(os.path.join(ICON_DIR, icon)):
            problems.append('%s: icon missing %s' % (a.get('id'), icon))
        entry = (a.get('entry') or '').replace('\\', '/')
        try:
            names = zip_names(pkg)
        except Exception as e:
            problems.append('%s: zip unreadable %s' % (a.get('id'), e))
            continue
        if entry and entry not in names:
            problems.append('%s: entry not in package (%s)' % (a.get('id'), entry))
    if not os.path.isfile(MANIFEST):
        problems.append('清单.txt missing')
    if problems:
        print('APP_CHECK_FAIL')
        for p in problems:
            print('- ' + p)
        return 1
    print('APP_CHECK_OK %d apps' % len(apps))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--id')
    ap.add_argument('--name')
    ap.add_argument('--version')
    ap.add_argument('--package')
    ap.add_argument('--package-name')
    ap.add_argument('--entry')
    ap.add_argument('--desc')
    ap.add_argument('--icon')
    ap.add_argument('--accent')
    ap.add_argument('--kind')
    ap.add_argument('--platform')
    a = ap.parse_args()
    if a.check:
        sys.exit(check())
    if not a.id:
        sys.exit('--id required')
    os.makedirs(APP_ROOT, exist_ok=True)
    publish(a)


if __name__ == '__main__':
    main()
