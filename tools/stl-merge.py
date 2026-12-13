#!/usr/bin/env python3
import struct, sys
def rd(p):
    with open(p, 'rb') as f:
        f.read(80)
        n = struct.unpack('<I', f.read(4))[0]
        out = []
        for _ in range(n):
            f.read(12)
            t = [struct.unpack('<3f', f.read(12)) for _ in range(3)]
            f.read(2)
            out.append(t)
        return out
out, ins = sys.argv[1], sys.argv[2:]
tris = []
for p in ins:
    tris += rd(p)
with open(out, 'wb') as f:
    f.write(b'\x00' * 80)
    f.write(struct.pack('<I', len(tris)))
    for t in tris:
        f.write(struct.pack('<3f', 0, 0, 0))
        for v in t:
            f.write(struct.pack('<3f', *v))
        f.write(struct.pack('<H', 0))
print('merged', len(tris), 'tris ->', out)
