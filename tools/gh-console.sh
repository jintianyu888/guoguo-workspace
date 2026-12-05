#!/bin/bash
# gh-console.sh — 常驻 GitHub 会话（独立配置，不吃飞书 profile）
# 用法: gh-console.sh start|stop|status|shot|run <js-file>
set -uo pipefail
CH=/home/j/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome
PROFILE=/home/j/.openclaw/browser-gh
PORT=9334
PW=/home/j/.npm-global/lib/node_modules/openclaw/node_modules/playwright-core
case "${1:-status}" in
  start)
    mkdir -p "$PROFILE"; chmod 700 "$PROFILE"
    systemctl --user stop browser-gh 2>/dev/null; systemctl --user reset-failed browser-gh 2>/dev/null
    systemd-run --user --unit=browser-gh --collect \
      --setenv=DISPLAY=:0 --setenv=WAYLAND_DISPLAY=wayland-0 --setenv=XDG_RUNTIME_DIR=/run/user/1000 \
      "$CH" --remote-debugging-port=$PORT --remote-allow-origins=* \
      --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check \
      --no-sandbox --disable-dev-shm-usage --window-size=1280,900 \
      "${2:-https://github.com/login}" >/tmp/browser-gh.log 2>&1
    sleep 4; curl -s -m 5 "http://127.0.0.1:$PORT/json/version" | head -c 40; echo
    ;;
  stop) systemctl --user stop browser-gh 2>/dev/null; echo stopped ;;
  status)
    systemctl --user is-active browser-gh
    curl -s -m 5 "http://127.0.0.1:$PORT/json/list" | python3 -c "import sys,json;d=json.load(sys.stdin);[print(p[\"url\"][:100]) for p in d if p.get(\"type\")==\"page\"]" 2>/dev/null
    ;;
  shot)
    node -e "const{chromium}=require(process.argv[1]);(async()=>{const b=await chromium.connectOverCDP(\"http://127.0.0.1:$PORT\");const p=b.contexts().flatMap(c=>c.pages()).find(x=>x.url().includes(\"github\"))||b.contexts()[0].pages()[0];if(!p){console.log(\"NOPAGE\");return}const out=\"/home/j/.openclaw/workspace/state/scratch/gh.png\";await p.screenshot({path:out,fullPage:false});console.log(\"SAVED\",out,\"URL\",p.url().slice(0,90));await b.close()})()" "$PW"
    ;;
  run) node "${2:?js file}" ;;
  *) echo "用法: $0 start|stop|status|shot|run <js>"; exit 2 ;;
esac
