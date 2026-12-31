#!/usr/bin/env bash
# swaybar_command : sway execs the bar command without a shell (no ";", no pipes), so the kill of the
# previous instance lives here. A sway reload re-runs swaybar_command without stopping the old bar.
# -x : match the process name only — this script's own cmdline holds "waybar.sh", never "waybar"
pkill -x waybar
sleep 0.3  # let the old instance release the layer surface before the new one binds it
exec waybar "$@"
