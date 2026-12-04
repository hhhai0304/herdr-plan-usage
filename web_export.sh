#!/usr/bin/env bash
# Publish the usage page data: one JSON file the browser page reads.
#
# A timer runs this (plan-usage-web.timer); nginx serves the file next to
# `web/index.html`. Written as `.part` and renamed, so a reader never sees half
# a file, and a failed fetch keeps the previous one in place.
set -uo pipefail

REPO=$(dirname "$(readlink -f "$0")")
OUT=${PLAN_USAGE_WEB_OUT:-${XDG_DATA_HOME:-$HOME/.local/share}/plan-usage-web/usage.json}

mkdir -p "$(dirname "$OUT")"
tmp="$OUT.part"
if python3 "$REPO/plan_usage.py" web >"$tmp" 2>/dev/null && [ -s "$tmp" ]; then
	mv -f "$tmp" "$OUT"
else
	rm -f "$tmp"
	echo "web_export: no payload written" >&2
	exit 1
fi
