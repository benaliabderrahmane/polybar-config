#!/usr/bin/env bash
# Compare the machine-specific names in config.ini against this machine.
#
# Everything in config.ini is portable except four kinds of name, all of which
# are assigned by the kernel or the display server and so differ per machine:
#
#   monitor =     X output names        (DP-2, eDP-1, HDMI-1, ...)
#   interface =   network interfaces    (enp0s31f6, wlp0s20f3, ...)
#   battery =     /sys/class/power_supply entry
#   adapter =     /sys/class/power_supply entry
#
# This prints one line per configured name saying whether it exists here, then
# lists what *is* available so the replacements can be copied straight in. Run
# it after cloning onto a new machine, and any time the bar starts showing
# "down" or a bar stops appearing after a hardware change.
#
# Exit status is 1 if anything is missing, so it can gate a setup script.

set -u

HERE=$(dirname "$(readlink -f "$0")")
CONFIG="${POLYBAR_CONFIG:-$HERE/config.ini}"
problems=0

# polybar.service loads local.env, so load it here too -- otherwise the
# ${env:...} values in config.ini would resolve to their fallbacks and get
# reported as missing even though the running bars are fine.
if [[ -r $HERE/local.env ]]; then
    set -a
    # shellcheck disable=SC1091
    . "$HERE/local.env"
    set +a
fi

if [[ ! -r $CONFIG ]]; then
    echo "config.ini not readable at $CONFIG" >&2
    exit 1
fi

# Every "<key> = <value>" in config.ini, printed as "section<TAB>value".
# Comments and trailing whitespace are stripped the same way polybar does it.
config_values() {
    local key=$1
    awk -v key="$key" '
        /^[[:space:]]*\[[^]]+\]/ {
            section = $0
            sub(/^[[:space:]]*\[/, "", section)
            sub(/\].*/, "", section)
            next
        }
        {
            line = $0
            sub(/^[[:space:]]+/, "", line)
            if (line !~ "^" key "[[:space:]]*=") next
            sub(/^[^=]*=[[:space:]]*/, "", line)
            sub(/[[:space:]]*[;#].*$/, "", line)
            sub(/[[:space:]]+$/, "", line)
            if (line != "") print section "\t" line
        }
    ' "$CONFIG"
}

# Expand polybar's ${env:NAME:fallback} the way polybar does, so what gets
# checked is the name the bars will actually use rather than the literal.
resolve() {
    local value=$1 name fallback
    [[ $value == '${env:'*'}' ]] || { printf '%s' "$value"; return; }
    value=${value#'${env:'}
    value=${value%'}'}
    if [[ $value == *:* ]]; then
        name=${value%%:*}
        fallback=${value#*:}
    else
        name=$value
        fallback=""
    fi
    printf '%s' "${!name:-$fallback}"
}

# Report on one key: check each configured value against a newline-delimited
# list of what exists on this machine.
check() {
    local key=$1 label=$2 available=$3 section raw value origin
    local found_any=0

    while IFS=$'\t' read -r section raw; do
        found_any=1
        value=$(resolve "$raw")
        # Say where an indirect value came from, so a wrong local.env entry is
        # not mistaken for a wrong config.ini entry.
        origin=""
        [[ $raw == "$value" ]] || origin=" (from ${raw})"
        if [[ $'\n'$available$'\n' == *$'\n'"$value"$'\n'* ]]; then
            printf '  ok      [%s] %s = %s%s\n' "$section" "$key" "$value" "$origin"
        else
            printf '  MISSING [%s] %s = %s%s\n' "$section" "$key" "$value" "$origin"
            problems=$((problems + 1))
        fi
    done < <(config_values "$key")

    (( found_any )) || printf '  (no %s entries in config.ini)\n' "$key"

    printf '  available %s:\n' "$label"
    if [[ -n $available ]]; then
        printf '    %s\n' $available
    else
        printf '    (none detected)\n'
    fi
    echo
}

echo "Checking $CONFIG against $(hostname)"
echo

echo "Monitors (X outputs):"
# polybar's own view of the outputs, which is what it will match against. An
# empty result usually means no X display is reachable from here (a bare TTY, or
# a Wayland session), not that the outputs are gone.
monitors=$(polybar --list-monitors 2>/dev/null | cut -d: -f1)
if [[ -z $monitors ]]; then
    echo "  cannot query X -- run this from inside the graphical session"
    echo "  (falling back to xrandr)"
    monitors=$(xrandr --listmonitors 2>/dev/null | awk 'NR>1 {print $NF}')
fi
check monitor "outputs" "$monitors"

echo "Network interfaces:"
# Skip loopback and the virtual interfaces that docker/tailscale/openvpn create;
# they are never what a network module should point at.
interfaces=$(ip -o link show 2>/dev/null | awk -F': ' '{print $2}' \
    | sed 's/@.*//' \
    | grep -Ev '^(lo|docker[0-9]|br-|veth|tailscale[0-9]|tun[0-9]|gpd[0-9]|virbr)' || true)
check interface "interfaces (en* = wired, wl* = wireless)" "$interfaces"

echo "Battery and AC adapter:"
power=$(ls /sys/class/power_supply/ 2>/dev/null | grep -Ev '^ucsi-' || true)
check battery "power supplies" "$power"
check adapter "power supplies" "$power"

if (( problems )); then
    cat <<EOF
$problems name(s) in config.ini do not exist on this machine.

Edit config.ini and replace them with values from the "available" lists above,
then apply the change:

    systemctl --user restart polybar.service

A module pointed at a missing *interface* just shows "down" -- harmless, and you
can delete the module from the modules-right lines instead of fixing it. A bar
pointed at a missing *monitor* will not start at all: polybar exits with
'Monitor "..." not found or disconnected'.
EOF
    exit 1
fi

echo "Everything in config.ini exists on this machine."
