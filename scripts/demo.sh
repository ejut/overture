#!/bin/sh
# Run Overture against a throwaway demo library: scripts/demo.sh [dir] [port]
# Everything lives under DIR (default /tmp/overture-demo); delete it to start over.
set -e
cd "$(dirname "$0")/.."
DIR="${1:-/tmp/overture-demo}"
PORT="${2:-8000}"
[ -d "$DIR/music" ] || python scripts/seed_demo.py "$DIR/music"
export OVERTURE_LIBRARY_ROOTS="$DIR/music" OVERTURE_DATA_DIR="$DIR/data"
echo "Open http://localhost:$PORT/"
exec uvicorn overture.main:app --port "$PORT"
