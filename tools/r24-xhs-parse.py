import sys, json

try:
    d = json.load(sys.stdin)
except Exception:
    print(0); sys.exit(0)
items = d.get('jobs') if isinstance(d, dict) else d
if items is None:
    items = d.get('items', []) if isinstance(d, dict) else []
c = 0
for j in items:
    blob = ' '.join(str(j.get(k, '')) for k in ('name', 'declarationKey', 'description'))
    blob += ' ' + json.dumps(j.get('payload', {}), ensure_ascii=False)
    if 'xhs' in blob.lower():
        c += 1
print(c)
