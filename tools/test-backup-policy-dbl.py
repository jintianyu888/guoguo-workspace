#!/usr/bin/env python3
# 回归：backup-policy 双删 bug（2026-12-15）。任一对象同批删除后必须仍 ≥2 份且含冷档。
import importlib.util, io, contextlib, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('bp', '/home/j/.openclaw/workspace/tools/backup-policy.py')
bp = importlib.util.module_from_spec(spec); spec.loader.exec_module(bp)

names = [
  '2026-12-10T01-02-48.446+08-00-openclaw-backup.tar.gz',
  '2026-12-11T01-02-07.085+08-00-openclaw-backup.tar.gz',
  '2026-12-13T01-02-32.379+08-00-openclaw-backup.tar.gz',
  '2026-12-14T01-02-48.204+08-00-openclaw-backup.tar.gz',
  '2026-12-15T01-02-23.544+08-00-openclaw-backup.tar.gz',
  '2026-12-16T01-02-23.544+08-00-openclaw-backup.tar.gz',
]
SIZE = 200 * 1024**3
inv = {}
for i, n in enumerate(names):
    locs = {'e': '/e/'+n, 'h': '/h/'+n, 'nas': '/nas/'+n} if i < 3 else {'e':'/e/'+n,'h':'/h/'+n,'nas':'/nas/'+n,'x':'/x/'+n}
    inv[n] = {'size': SIZE, 'locs': locs, 'locs_size': {k: SIZE for k in locs}}

bp.scan = lambda: inv
bp.du = lambda p: SimpleNamespace(used=90, total=100, free=10)
bp.STATE = Path(tempfile.mkdtemp())
bp.LOG = bp.STATE / 'log'
sys.argv = ['backup-policy.py', '--dry']
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = bp.main()
import json, glob
pl = sorted(glob.glob(str(bp.STATE / 'plan-*.json')))[-1]
plan = json.load(open(pl))
print('plan deletes:', [(d['loc'], d['name'][:10], d.get('rest')) for d in plan['deletes']])
from collections import defaultdict
by = defaultdict(list)
for d in plan['deletes']: by[d['name']].append(d['loc'])
bad = 0
for n, ls in by.items():
    solid = set(inv[n]['locs'])
    rest = solid - set(ls)
    if len(rest) < 2 or not (rest & {'h','nas'}):
        bad += 1; print('BAD', n, ls, rest)
    if len(ls) > len(solid) - 2:
        bad += 1; print('TOO MANY', n, ls)
print('objects', len(inv), 'deletes', len(plan['deletes']), 'BAD', bad)
sys.exit(1 if bad else 0)
