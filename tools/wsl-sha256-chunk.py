#!/usr/bin/env python3
# 2026-12-15 9p 大文件 sha256sum 报 Cannot allocate memory → 1MB 分块读算（失败降块重试）
import hashlib, sys, os, time
path, out = sys.argv[1], sys.argv[2]
h = hashlib.sha256(); n = 0
f = open(path, 'rb')
bs = 1024 * 1024
while True:
    try:
        b = f.read(bs)
    except OSError as e:
        bs = max(64 * 1024, bs // 4); time.sleep(0.2); continue
    if not b: break
    h.update(b); n += len(b)
f.close()
with open(out + '.part', 'w') as g:
    g.write('%s  %s\n' % (h.hexdigest(), os.path.basename(path)))
os.replace(out + '.part', out)
print('OK', n, h.hexdigest())
