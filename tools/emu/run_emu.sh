#!/bin/bash
# run_emu.sh <outdir> <script> <shots>: runs hk3ds.3dsx in the Azahar core, shots as PNG. It's tools/emu/run_emu.py
# (Linux and Windows; python3 tools/emu/run_emu.py --help for recording, --start, --hd...) with these arguments.
# HK_SAVE="<save file contents>" starts from that save.
here=$(dirname "$0"); args=("$1" --script "${2:-600:}")
[ -n "$3" ] && args+=(--shots "$3")
if [ -n "$HK_SAVE" ]; then s=$(mktemp); printf "$HK_SAVE" > "$s"; args+=(--save "$s"); fi
exec python3 "$here/run_emu.py" "${args[@]}"
