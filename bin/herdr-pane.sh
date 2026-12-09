#!/bin/sh
# Herdr plugin pane launcher: run forest-walk with a Python that is new enough.
# Herdr starts plugin commands from the plugin root, where forest_walk.py lives.
for py in python3.15 python3.14 python3.13 python3.12 python3; do
  if command -v "$py" >/dev/null 2>&1 &&
     "$py" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
    exec "$py" forest_walk.py "$@"
  fi
done
echo "forest-walk needs Python 3.12 or newer, and none was found on PATH."
echo "Install one (for example: brew install python) and open the pane again."
echo
printf "Press Enter to close this pane. "
read -r _
exit 1
