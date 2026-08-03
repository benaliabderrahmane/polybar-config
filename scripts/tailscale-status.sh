#!/usr/bin/env bash
# Peers reachable on the tailnet -- mainly the desktop, when working away from it.
if ! status=$(tailscale status 2>/dev/null); then
    echo "%{F#707880}TS off%{F-}"
    exit 0
fi

# Line 1 is this machine; count the remaining tailnet nodes that aren't offline.
n=$(printf '%s\n' "$status" | awk 'NR>1 && /^100\./ && !/offline/' | wc -l)

if [ "$n" -gt 0 ]; then
    echo "%{F#8ABEB7}TS%{F-} $n"
else
    echo "%{F#707880}TS 0%{F-}"
fi
