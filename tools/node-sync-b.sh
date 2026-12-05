#!/usr/bin/env bash
# node-sync-b.sh — B 机 OpenClaw 版本与 A 对齐（零 token，走工人通道）
# 用法: bash tools/node-sync-b.sh --check | --upgrade
set -uo pipefail
W=/home/j/.openclaw/workspace
CMD=/mnt/b/in/cmd
OUT=/mnt/b/out/jobs
SHARE=/mnt/b
mkdir -p "$CMD" 2>/dev/null
ACT="${1:---check}"
A_VER=$(timeout 30 python3 -c "import json;print(json.load(open('/home/j/.npm-global/lib/node_modules/openclaw/package.json'))['version'])" 2>/dev/null | head -1)
[ -z "$A_VER" ] && { echo "ERR: 取不到 A 版本"; exit 2; }
echo "A 版本: $A_VER"
if [ "$ACT" = "--check" ]; then
  PS='$ErrorActionPreference="Continue"
$mjs = Join-Path $env:APPDATA "npm\node_modules\openclaw\package.json"
if (Test-Path $mjs) { $v = (Get-Content $mjs -Raw | ConvertFrom-Json).version; "B_VER $v" } else { "B_VER none" }
Write-Output "CHECK_DONE"'
else
  PS='$ErrorActionPreference="Continue"
$mjs = Join-Path $env:APPDATA "npm\node_modules\openclaw\package.json"
if (Test-Path $mjs) { "BEFORE " + (Get-Content $mjs -Raw | ConvertFrom-Json).version } else { "BEFORE none" }
& npm install -g openclaw@latest 2>&1 | Select-Object -Last 6
if (Test-Path $mjs) { "AFTER " + (Get-Content $mjs -Raw | ConvertFrom-Json).version } else { "AFTER none" }
Stop-ScheduledTask -TaskName "OpenClaw Node" -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName "OpenClaw Node" -ErrorAction SilentlyContinue
Start-Sleep -Seconds 10
Get-ScheduledTask -TaskName "OpenClaw Node" | ForEach-Object { "STATE " + $_.State }
Write-Output "UPGRADE_DONE"'
fi
printf '%s\r\n' "$PS" > "$CMD/b-ver.ps1"
timeout 200 bash "$W/tools/b-run.sh" b-ver.ps1 2>&1 | tail -12
