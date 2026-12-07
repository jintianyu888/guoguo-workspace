#!/usr/bin/env python3
# model-read.py - 模型管家只读入口：固定本地 ollama API，禁止任意 URL/POST
import json
import subprocess
import sys
import urllib.request

BASE = 'http://127.0.0.1:11434'
TIMEOUT = 20


def get(path):
    req = urllib.request.Request(BASE + path, method='GET')
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode('utf-8', 'replace')


def show(name):
    body = json.dumps({'name': name}).encode('utf-8')
    req = urllib.request.Request(BASE + '/api/show', data=body,
                                 headers={'Content-Type': 'application/json'},
                                 method='POST')
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode('utf-8', 'replace')


def main():
    args = sys.argv[1:]
    if not args:
        print('用法: model-read.py tags|ps|version|list|show <name>|footer <model>', file=sys.stderr)
        return 2
    cmd = args[0]
    if cmd == 'tags':
        print(get('/api/tags'))
    elif cmd == 'ps':
        print(get('/api/ps'))
    elif cmd == 'version':
        print(get('/api/version'))
    elif cmd == 'list':
        data = json.loads(get('/api/tags'))
        for m in data.get('models', []):
            print('%-40s %8.1f GB  %s' % (m.get('name', '?'), m.get('size', 0) / 1e9, m.get('modified_at', '')))
    elif cmd == 'show':
        if len(args) != 2 or not args[1]:
            print('show 需要且只需要一个模型名', file=sys.stderr)
            return 2
        print(show(args[1]))
    elif cmd == 'footer':
        if len(args) != 2:
            print('footer 需要模型名', file=sys.stderr)
            return 2
        p = subprocess.run([sys.executable,
                            '/home/j/.openclaw/workspace/tools/model-footer.py', args[1]],
                           capture_output=True, text=True, timeout=30)
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        return p.returncode
    else:
        print('未知子命令: ' + cmd, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('model-read error: %s' % e, file=sys.stderr)
        sys.exit(1)
