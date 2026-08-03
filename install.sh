#!/usr/bin/env bash
# Set this config up on a fresh machine. Safe to re-run.
#
# What it does, all of it reversible (see "Uninstall" in README.md):
#   1. checks polybar and python3 are present
#   2. makes sure the config lives at ~/.config/polybar (symlinks it if not)
#   3. marks the scripts executable
#   4. links systemd/polybar.service into ~/.config/systemd/user and enables it
#   5. disables a leftover GNOME autostart entry, which would double-start bars
#   6. runs doctor.sh to report names that do not exist on this machine
#
# It deliberately does not edit config.ini. Which monitors and interfaces this
# machine has is doctor.sh's job to report and yours to decide -- a script
# guessing that "the first en* interface" replaces a specific one gets it wrong
# on exactly the multi-NIC machines where it matters.

set -euo pipefail

REPO=$(dirname "$(readlink -f "$0")")
TARGET="$HOME/.config/polybar"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT=polybar.service

step() { printf '\n==> %s\n' "$1"; }

step "Checking dependencies"
missing=()
command -v polybar >/dev/null || missing+=(polybar)
command -v python3 >/dev/null || missing+=(python3)
if (( ${#missing[@]} )); then
    echo "missing: ${missing[*]}" >&2
    echo "on Debian/Ubuntu: sudo apt install ${missing[*]}" >&2
    exit 1
fi
echo "polybar $(polybar --version | head -1 | awk '{print $2}'), $(python3 --version)"

# supervise.sh, the systemd unit and config.ini's exec= lines all refer to
# ~/.config/polybar by absolute path, so the config has to be reachable there.
# Cloning straight to that path is the normal case; a symlink covers keeping the
# clone inside a wider dotfiles repo.
step "Checking location"
if [[ $REPO == "$(readlink -f "$TARGET" 2>/dev/null)" ]]; then
    echo "$TARGET -> $REPO"
elif [[ -e $TARGET || -L $TARGET ]]; then
    echo "$TARGET already exists and is not this checkout." >&2
    echo "Move it aside, then re-run:  mv $TARGET $TARGET.bak" >&2
    exit 1
else
    mkdir -p "$(dirname "$TARGET")"
    ln -s "$REPO" "$TARGET"
    echo "linked $TARGET -> $REPO"
fi

step "Making scripts executable"
chmod +x "$REPO"/*.sh "$REPO"/scripts/*.sh "$REPO"/scripts/*.py
echo "done"

step "Installing $UNIT"
mkdir -p "$UNIT_DIR"
# A symlink rather than a copy, so pulling this repo updates the unit too.
# Removed first: ln -sf onto an existing symlink-to-a-directory would otherwise
# create the link *inside* the target.
rm -f "$UNIT_DIR/$UNIT"
ln -s "$REPO/systemd/$UNIT" "$UNIT_DIR/$UNIT"
systemctl --user daemon-reload
systemctl --user enable --now "$UNIT"
echo "$(systemctl --user is-enabled $UNIT), $(systemctl --user is-active $UNIT)"

# The unit supervises the bars; a .desktop entry starts them once. Both together
# means two sets of bars, and the .desktop set is the one that never comes back
# after a suspend/resume drops an external output.
step "Checking for a conflicting autostart entry"
autostart="$HOME/.config/autostart/polybar.desktop"
if [[ -f $autostart ]]; then
    if grep -q '^X-GNOME-Autostart-enabled=false' "$autostart"; then
        echo "$autostart present but already disabled"
    else
        printf 'X-GNOME-Autostart-enabled=false\n' >> "$autostart"
        echo "disabled $autostart (polybar.service supervises the bars instead)"
    fi
else
    echo "none"
fi

step "Checking this machine against config.ini"
# doctor.sh exits 1 when something needs editing; that is information, not an
# install failure, so it must not trip `set -e`.
"$REPO/doctor.sh" || true

cat <<EOF

==> Done.

If doctor.sh reported anything MISSING, edit config.ini to match this machine
(see "Adapting to a different machine" in README.md), then:

    systemctl --user restart polybar.service

The Claude module needs Claude Code to have logged in at least once -- it reads
the OAuth token from ~/.claude/.credentials.json. Until then it shows "CL --".
EOF
