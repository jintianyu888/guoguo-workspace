#!/usr/bin/env bash
# oneclick-rescue.sh v6 —— 仅作兼容转发（2026-12-10）
# 背景：本文件 v5 与 tools/desktop-rescue.sh 是两份「一键自救」，行为不一致（v5 仍提示已删除的桌面 bat）。
# 现统一到 desktop-rescue.sh 一个执行体：果盘→果核→维护→一键自救 / 急救包 OpenClaw-一键自救.bat / console-cmd rescue 三条入口都走它。
# 本文件保留只为兼容旧调用（如 tools/full-selfcheck.sh），不再自带逻辑，避免两套行为分叉。
exec bash "$(dirname "$0")/desktop-rescue.sh" "$@"
