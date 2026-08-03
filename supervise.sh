#!/usr/bin/env bash
# Keeps exactly one polybar running per connected monitor.
#
# Each bar in config.ini is pinned to a single output (monitor = DP-2, ...), and
# polybar shuts itself down when that output is not there:
#
#   error: Uncaught exception, shutting down: Monitor "DP-1" not found or disconnected
#
# Suspend/resume and dock/undock make the external outputs vanish for a moment.
# Under the old one-shot launcher that killed those bars for good -- only eDP-1,
# the built-in panel that never disappears, survived. This loop notices a bar
# that is missing while its monitor is present, and starts it again.

set -u

CONFIG="$HOME/.config/polybar/config.ini"
INTERVAL="${POLYBAR_SUPERVISE_INTERVAL:-5}"

# Bars to manage: every [bar/NAME] section in config.ini that itself declares a
# "monitor = ..." line. The template sections (bar/base, bar/secondary) declare
# no monitor and so are skipped. Adding a monitor-pinned bar to config.ini is
# therefore enough -- this script does not need editing to pick it up.
bar_targets() {
    awk '
        /^[[:space:]]*\[bar\/[^]]+\]/ {
            section = $0
            sub(/^[[:space:]]*\[bar\//, "", section)
            sub(/\].*/, "", section)
            next
        }
        /^[[:space:]]*\[/ { section = ""; next }
        section != "" && /^[[:space:]]*monitor[[:space:]]*=/ {
            value = $0
            sub(/^[^=]*=[[:space:]]*/, "", value)
            sub(/[[:space:]]*[;#].*$/, "", value)
            sub(/[[:space:]]+$/, "", value)
            if (value != "") { print section "\t" value; section = "" }
        }
    ' "$CONFIG"
}

# True if some polybar process was invoked with this bar name as its last
# argument. Reading cmdline rather than trusting the process name also means an
# already-exited process can never be mistaken for a live bar: the kernel
# reports an empty cmdline for one, which the length check below rejects.
bar_is_running() {
    local want=$1 pid args
    for pid in $(pgrep -x polybar 2>/dev/null); do
        mapfile -t -d '' args < "/proc/$pid/cmdline" 2>/dev/null || continue
        (( ${#args[@]} )) || continue
        [[ ${args[-1]} == "$want" ]] && return 0
    done
    return 1
}

# polybar retries a failed inotify watch several times a second. On this host
# fs.inotify.max_user_instances (128) is already used up by other applications
# (a dozen VS Code processes, Spotify, wireplumber, ...), so internal/battery
# emits that error ~9 times a second, forever, into the journal. The module
# itself is fine -- it still reports via its poll-interval fallback -- so the
# message is pure noise. Drop only that line; everything else reaches the
# journal. Raising the limit removes the cause, and then this stops matching:
#
#   sudo sysctl -w fs.inotify.max_user_instances=512
#   echo 'fs.inotify.max_user_instances=512' | sudo tee /etc/sysctl.d/90-inotify.conf
#
exec 3> >(grep --line-buffered -vF 'Error while creating inotify watch' >&2)

while :; do
    # One X query per cycle. If X is not reachable the list comes back empty and
    # nothing is started, which is the safe direction to fail in.
    connected=$'\n'$(polybar --list-monitors 2>/dev/null | cut -d: -f1)$'\n'

    while IFS=$'\t' read -r bar monitor; do
        [[ $connected == *$'\n'"$monitor"$'\n'* ]] || continue
        bar_is_running "$bar" && continue

        echo "starting bar '$bar' on $monitor"
        # setsid --fork detaches the bar so this supervisor never accumulates
        # children to reap. The bar stays inside this unit's cgroup, so
        # `systemctl --user stop polybar` still takes it down with us.
        # Both streams go through fd 3 (the noise filter opened above).
        MONITOR="$monitor" setsid --fork \
            polybar --config="$CONFIG" "$bar" >&3 2>&3 &
    done < <(bar_targets)

    sleep "$INTERVAL"
done
