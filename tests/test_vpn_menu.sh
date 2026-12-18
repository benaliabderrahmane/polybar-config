#!/usr/bin/env bash
# Runs scripts/vpn-menu.sh against stub openvpn3/zenity/notify-send and checks
# which configs it connects and disconnects. Usage: tests/test_vpn_menu.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
bin=$(mktemp -d); trap 'rm -rf "$bin"' EXIT
export LOG=$bin/log

cat >"$bin/openvpn3" <<'EOF'
#!/usr/bin/env bash
case $1 in
  sessions-list) for n in $ACTIVE; do echo " Config name: $n"; done ;;
  configs-list) echo "Configuration Name   Last used"; echo "-----"
                for n in $CONFIGS; do echo "$n   -"; done ;;
  session-start) echo "start $3" >>"$LOG"; [ "$3" != client ] ;;
  session-manage) echo "stop $3" >>"$LOG" ;;
esac
EOF
cat >"$bin/zenity" <<'EOF'
#!/usr/bin/env bash
echo "$*" >>"$LOG.zenity"; [ -n "${CANCEL:-}" ] && exit 1; echo "$PICK"
EOF
echo 'echo "notify ${@: -2:1}" >>"$LOG"' >"$bin/notify-send"
chmod +x "$bin"/*

fail=0
check() {  # name, ACTIVE, PICK, expected log (sorted), [CANCEL]
    : >"$LOG"
    PATH=$bin:$PATH CONFIGS="a b c client a" ACTIVE=$2 PICK=$3 CANCEL=${5:-} "$here/../scripts/vpn-menu.sh"
    got=$(sort "$LOG" | tr '\n' ';')
    [ "$got" = "$4" ] && echo "ok   $1" || { echo "FAIL $1: got '$got' want '$4'"; fail=1; }
}
check "connect second vpn"       "a"   "a|b"      "start b;"
check "disconnect one of two"    "a b" "b"        "stop a;"
check "swap"                     "a"   "c"        "start c;stop a;"
check "untick all"               "a b" ""         "stop a;stop b;"
check "cancel changes nothing"   "a b" ""         ""                 1
check "login config cleans up"   ""    "client"   "notify VPN client failed;start client;stop client;"
grep -q 'TRUE a FALSE b' "$LOG.zenity" || { echo "FAIL active not ticked first / dup config listed"; fail=1; }
exit $fail
