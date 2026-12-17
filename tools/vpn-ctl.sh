#!/usr/bin/env bash
# vpn-ctl.sh —— 慢头云(Clash/mihomo 内核)开关：on=rule+系统代理开，off=direct+系统代理关
# 用法: bash tools/vpn-ctl.sh on|off|status
set -uo pipefail
W=/home/j/.openclaw/workspace
PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
WIN=/mnt/c/ProgramData/oc-vpn-ctl.ps1
[ -f "$W/tools/vpn-ctl.ps1" ] || { echo "missing vpn-ctl.ps1"; exit 2; }
cmp -s "$W/tools/vpn-ctl.ps1" "$WIN" 2>/dev/null || cp "$W/tools/vpn-ctl.ps1" "$WIN"
"$PS" -NoProfile -ExecutionPolicy Bypass -File 'C:\ProgramData\oc-vpn-ctl.ps1' "${1:-status}" 2>&1 | tr -d '\r'
