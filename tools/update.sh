#!/usr/bin/env bash
# Keep the Parlay builder up to date. Run from anywhere:
#
#     bash ~/Projects/Boxscore-Whisperer/tools/update.sh          # stats, lines, injuries, margins, feed
#     bash ~/Projects/Boxscore-Whisperer/tools/update.sh --push   # ... and update the phone page too
#     bash ~/Projects/Boxscore-Whisperer/tools/update.sh --quick  # lines + injuries only
#
# Everything is in tools/update_all.py; this only finds the repo and the right python.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
exec "${PYTHON:-python3}" -u tools/update_all.py "$@"
