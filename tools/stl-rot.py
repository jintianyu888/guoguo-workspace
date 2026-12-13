#!/usr/bin/env python3
"""二进制 STL 绕 X 轴翻 180°（p→(x,-y,-z)，同时反转缠绕保证法线一致）。
用法: stl-rot.py <in.stl> <out.stl> [--axis x|y]
"""
import struct, sys, pathlib

def main():
    src, dst = sys.argv[1], sys.argv[2]
    axis = 'x'
    if '--axis' in sys.argv:
        axis = sys.argv[sys.argv.index('--axis') + 1]
    def rot(p):
        return (p[0], -p[1], -p[2]) if axis.lower() == 'x' else (-p[0], p[1], -p[2])
    data = pathlib.Path(src).read_bytes()
    n = struct.unpack('<I', data[80:84])[0]
    out = bytearray(data[:84])
    off = 84
    for _ in range(n):
        v = struct.unpack('<12fH', data[off:off+50]); off += 50
        nrm = rot(v[0:3]); a = rot(v[3:6]); b = rot(v[6:9]); c = rot(v[9:12])
        # 绕 X 轴 180° 属于旋转，不改变朝向，顶点顺序保持 a,b,c
        out += struct.pack('<12fH', *nrm, *a, *b, *c, v[12])
    pathlib.Path(dst).write_bytes(bytes(out))
    print('写出 %s（%d 三角）' % (dst, n))

if __name__ == '__main__':
    main()
