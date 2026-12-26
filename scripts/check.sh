#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
LUA="${LUA:-lua5.1}"
export LUA_PATH='src/?.lua;;'
export PYTHONDONTWRITEBYTECODE=1
for suite in unit access dns ownership lifecycle selection subscription node_api openclash luci workspaces status configure service_status dashboard_api; do
    "$LUA" "tests/$suite.lua"
done
for suite in gateway monitoring forwarding quality_rules diagnostics_ui acceleration-display coexistence packaging; do
    python3 "tests/$suite.py"
done
node tests/dashboard-traffic.js
(
    cd integrations/xianniu-router
    python3 build_ipk.py
    node tests/member-clock.js
    PYTHONPATH=src:. python3 -m unittest discover -s tests
)
