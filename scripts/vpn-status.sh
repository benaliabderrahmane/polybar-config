#!/usr/bin/env bash
# Reflects the openvpn3 sessions managed by the `vpn`/`vpnoff` shell functions in ~/.bash_aliases.
names=$(openvpn3 sessions-list 2>/dev/null | awk -F': *' '/Config name/ {print $2}' | paste -sd, - | sed 's/,/, /g')

if [ -n "$names" ]; then
    echo "%{F#8ABEB7}VPN%{F-} $names"
else
    echo "%{F#707880}VPN off%{F-}"
fi
