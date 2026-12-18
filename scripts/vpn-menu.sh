#!/usr/bin/env bash
# Click handler for module/vpn: a checklist of every openvpn3 config with the
# connected ones ticked. Tick to connect, untick to disconnect.
active=$(openvpn3 sessions-list 2>/dev/null | awk -F': *' '/Config name/ {print $2}' | sort -u)
configs=$(openvpn3 configs-list 2>/dev/null | awk '!/^-/ && !/Configuration Name/ && NF {print $1}' | sort -u)

rows=()
for n in $active; do rows+=(TRUE "$n"); done
for n in $(comm -23 <(echo "$configs") <(echo "$active")); do rows+=(FALSE "$n"); done

picked=$(zenity --list --checklist --title VPN --text "Tick to connect, untick to disconnect" \
    --column "" --column Config --width 300 --height 500 "${rows[@]}") || exit 0  # cancelled
picked=$(tr '|' '\n' <<<"$picked" | sort)

connect() {
    # stdin closed: a config that wants a login fails here instead of hanging.
    out=$(timeout 60 openvpn3 session-start --config "$1" </dev/null 2>&1) && return
    openvpn3 session-manage --config "$1" --disconnect >/dev/null 2>&1  # drop the half-open session
    notify-send -u critical "VPN $1 failed" "$(tail -n 3 <<<"$out")
Needs a login? Run: vpn $1"
}

for n in $(comm -23 <(echo "$active") <(echo "$picked")); do
    openvpn3 session-manage --config "$n" --disconnect >/dev/null 2>&1 \
        || notify-send -u critical "VPN $n" "disconnect failed"
done
for n in $(comm -13 <(echo "$active") <(echo "$picked")); do connect "$n" & done
wait
