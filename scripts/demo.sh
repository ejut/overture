#!/bin/sh
# Run Overture against a throwaway demo library: scripts/demo.sh [dir] [port]
# Everything lives under DIR (default /tmp/overture-demo); delete it to start over.
# Sign in as demo / demo-password (an administrator).
set -e
cd "$(dirname "$0")/.."
DIR="${1:-/tmp/overture-demo}"
PORT="${2:-8000}"
[ -d "$DIR/music" ] || python scripts/seed_demo.py "$DIR/music"
export OVERTURE_LIBRARY_ROOTS="$DIR/music" OVERTURE_DATA_DIR="$DIR/data"
export OVERTURE_ADMIN_USER=demo OVERTURE_ADMIN_PASSWORD=demo-password
echo "Open http://localhost:$PORT/  (user: demo, password: demo-password)"
exec uvicorn overture.main:app --port "$PORT"
