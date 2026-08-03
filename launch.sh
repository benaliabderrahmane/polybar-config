#!/usr/bin/env bash
# Restart the bars now.
#
# polybar.service owns their lifecycle: its supervisor re-creates any bar whose
# monitor comes back, so restarting the service is all this needs to do. This
# script used to start the bars itself, once, which is why they stayed gone
# after a suspend/resume dropped the external outputs -- see supervise.sh.

exec systemctl --user restart polybar.service
