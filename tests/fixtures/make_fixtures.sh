#!/bin/sh
# Regenerates the tiny untagged audio fixtures. Requires ffmpeg with libmp3lame.
set -e
cd "$(dirname "$0")"
SRC="-nostdin -fflags +bitexact -f lavfi -i anullsrc=r=44100:cl=mono -t 0.3"
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a flac silent.flac
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a libmp3lame -b:a 32k \
  -write_xing 0 -write_id3v2 0 -write_id3v1 0 silent.mp3
# ffmpeg always stamps an encoder tag; strip it so the fixtures start untagged (needs mutagen).
python - <<'PY'
from mutagen.flac import FLAC
from mutagen.id3 import ID3

FLAC("silent.flac").delete()
ID3("silent.mp3").delete("silent.mp3")
PY
