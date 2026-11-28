#!/bin/bash
# HK3DS: build the game from your own copy of Hollow Knight, with one command. The build itself is tools/build.py,
# which runs on Linux and on Windows; this runs it with the same options, so `tools/build.sh --hd --jobs 4` works as
# before (tools/build.sh --help lists them).
here=$(dirname "$0")
for py in "$PYTHON" python3 python; do
  [ -n "$py" ] && command -v "$py" >/dev/null 2>&1 && exec "$py" "$here/build.py" "$@"
done
echo "Python 3 isn't installed (on Ubuntu: sudo apt update && sudo apt install python3)" >&2
exit 1
