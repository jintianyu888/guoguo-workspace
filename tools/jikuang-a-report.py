#!/usr/bin/env python3
# jikuang-a-report.py - A机(果果主机) 采集上报：Windows 侧指标 + WSL GPU，每 10 秒 POST 到本机 18892 机况服务
import json, os, shutil, subprocess, time, urllib.request

SERVER = os.environ.get('JIKUANG_SERVER', 'http://127.0.0.1:18892')
INTERVAL = int(os.environ.get('JIKUANG_INTERVAL', '10'))
NVS = '/usr/lib/wsl/lib/nvidia-smi'
PWSH = '/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe'

WIN_QUERY = (
    "$os=Get-CimInstance Win32_OperatingSystem;"
    "$cpu=(Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter \"Name='_Total'\").PercentProcessorTime;"
    "$d=Get-CimInstance Win32_LogicalDisk -Filter \"DriveType=3\" | ForEach-Object { @{mount=$_.DeviceID;total=[double]$_.Size;free=[double]$_.FreeSpace} };"
    "@{cpu=[double]$cpu;memUsed=[double]$os.TotalVisibleMemorySize*1024-[double]$os.FreePhysicalMemory*1024;"
    "memTotal=[double]$os.TotalVisibleMemorySize*1024;disk=@($d)} | ConvertTo-Json -Compress -Depth 5"
)

_win = {'ts': 0, 'data': None}

def win_stats(ttl=25):
    if _win['data'] and time.time() - _win['ts'] < ttl:
        return _win['data']
    try:
        r = subprocess.run([PWSH, '-NoProfile', '-Command', WIN_QUERY], capture_output=True, text=True, timeout=20)
        d = json.loads(r.stdout.strip())
        _win['data'] = d
        _win['ts'] = time.time()
        return d
    except Exception:
        return _win['data']

def cpu_pct_wsl():
    def snap():
        with open('/proc/stat') as f:
            p = [int(x) for x in f.readline().split()[1:]]
        idle = p[3] + (p[4] if len(p) > 4 else 0)
        return sum(p), idle
    a = snap(); time.sleep(0.3); b = snap()
    dt = b[0] - a[0]; di = b[1] - a[1]
    return round(100.0 * (dt - di) / dt, 1) if dt > 0 else None

def mem_wsl():
    info = {}
    with open('/proc/meminfo') as f:
        for line in f:
            k, v = line.split(':', 1)
            info[k] = int(v.strip().split()[0]) * 1024
    total = info.get('MemTotal', 0)
    return {'used': total - info.get('MemFree', 0) - info.get('Buffers', 0) - info.get('Cached', 0), 'total': total}

def disks_wsl():
    out = []
    for mnt in ('/', '/mnt/c', '/mnt/d'):
        try:
            u = shutil.disk_usage(mnt)
            out.append({'mount': mnt, 'total': u.total, 'free': u.free})
        except Exception:
            pass
    return out

def gpus():
    out = []
    if not os.path.exists(NVS):
        return out
    try:
        r = subprocess.run([NVS, '--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu',
                            '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5)
        for line in r.stdout.strip().splitlines():
            p = [x.strip() for x in line.split(',')]
            if len(p) >= 5:
                out.append({'name': p[0].replace('NVIDIA ', ''), 'util': float(p[1]),
                            'memUsed': float(p[2]) * 1048576, 'memTotal': float(p[3]) * 1048576,
                            'tempC': float(p[4])})
    except Exception:
        pass
    return out

def report():
    w = win_stats()
    if w:
        cpu = {'cores': os.cpu_count(), 'pct': round(float(w.get('cpu') or 0), 1)}
        mem = {'used': float(w.get('memUsed') or 0), 'total': float(w.get('memTotal') or 0)}
        disk = [{'mount': x['mount'], 'total': float(x['total']), 'free': float(x['free'])}
                for x in (w.get('disk') or []) if x]
        up = None
    else:
        cpu = {'cores': os.cpu_count(), 'pct': cpu_pct_wsl()}
        mem = mem_wsl()
        disk = disks_wsl()
        up = None
    g = gpus()
    try:
        with open('/proc/uptime') as f:
            up = int(float(f.read().split()[0]))
    except Exception:
        pass
    payload = {'machine': 'A', 'host': 'GY', 'upSec': up, 'cpu': cpu, 'mem': mem,
               'disk': disk[:4], 'gpu': g,
               'temps': {'gpu': (g[0]['tempC'] if g and g[0].get('tempC') is not None else None)},
               'src': 'windows' if w else 'wsl'}
    req = urllib.request.Request(SERVER + '/report', data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=5).read()

if __name__ == '__main__':
    while True:
        try:
            report()
        except Exception as e:
            print('report failed:', e, flush=True)
        time.sleep(INTERVAL)
