#!/usr/bin/env bash
# Reflects the openvpn3 session managed by the `vpn`/`vpnoff` shell functions in ~/.bash_aliases.
name=$(openvpn3 sessions-list 2>/dev/null | awk -F': *' '/Config name/ {print $2; exit}')

if [ -n "$name" ]; then
    echo "%{F#8ABEB7}VPN%{F-} $name"
else
    echo "%{F#707880}VPN off%{F-}"
fi
