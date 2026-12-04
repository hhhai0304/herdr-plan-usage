#!/usr/bin/env bash
# hc-usage — the plan-usage line, where herdr-core has no tab bar to put it in.
#
# herdr has a tab bar and a plugin surface; herdr-core has neither. What a
# herdr-core terminal does have is its own title, which every client shows (the
# Herdr app, Ovis, `hc ls`/`hc get`). So that is where the meter lives:
#
#   hc-usage start    start the watch terminal if it is not already up (a unit runs this)
#   hc-usage watch    keep a terminal whose title and body are the usage line
#   hc-usage once     refresh now and print the line (cron, an agent, a script)
#
# Neither path fetches more often than the tool allows: `bar` keeps a 5-minute
# floor per provider, `refresh` a 30-second one.
set -uo pipefail

PLAN_USAGE=${PLAN_USAGE:-$HOME/dev/herdr-plan-usage/plan_usage.py}
REFRESH_SECONDS=${REFRESH_SECONDS:-120}

plan_usage() { python3 "$PLAN_USAGE" "$@"; }

once() { plan_usage refresh 2>/dev/null | tail -1; }

# Idempotent: one *live* terminal per core. A finished one still answers to the
# name, and `hc get` also resolves a terminal of the same name on another machine
# (`pi/t9`), so the state is checked as well as the address.
start() {
	# One *live* terminal per core. A finished one still answers to the name, and
	# `hc get` also resolves a terminal of the same name on another machine
	# (`pi/t9`), so the address and the state are both checked.
	if hc get usage 2>/dev/null | python3 -c '
import json, sys
d = json.load(sys.stdin)
addr, state = d.get("address", ""), d.get("state", "")
sys.exit(0 if addr and "/" not in addr and state == "live" else 1)' 2>/dev/null; then
		return 0
	fi
	hc run --bg --name usage --cwd "$HOME" --no-parent --no-notify --keep -- "$0" watch >/dev/null
}

watch() {
	local line row
	while :; do
		line=$(plan_usage bar 2>/dev/null | tail -1)
		[ -n "$line" ] || line="plan usage: no reading"
		printf '\033]0;%s\007' "$line" # OSC 0: the title a client renders as the tab
		clear 2>/dev/null || true
		printf '%s\n\n' "$line"
		# `detail` is the panel's own body with its live footer dropped: this body only
		# repaints, so a peek at it shows the detail instead of keys it cannot take.
		plan_usage detail 2>/dev/null
		printf '\n  page   : https://ssh-pi.haiho.net/usage/  (same data, laid out for a browser)\n'
		printf '  refresh: hc-usage once\n'
		sleep "$REFRESH_SECONDS"
	done
}

case "${1:-watch}" in
start) start ;;
once) once ;;
watch) watch ;;
*)
	echo "usage: $(basename "$0") [start|watch|once]" >&2
	exit 2
	;;
esac
