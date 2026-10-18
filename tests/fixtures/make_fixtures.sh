#!/bin/sh
# Regenerates the tiny untagged audio fixtures. Requires ffmpeg with libmp3lame, libopus, aac and the native vorbis encoder.
set -e
cd "$(dirname "$0")"
SRC="-nostdin -fflags +bitexact -f lavfi -i anullsrc=r=44100:cl=mono -t 0.3"
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a flac silent.flac
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a libmp3lame -b:a 32k \
  -write_xing 0 -write_id3v2 0 -write_id3v1 0 silent.mp3
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -ac 2 -c:a vorbis -strict -2 silent.ogg
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a libopus -b:a 24k silent.opus
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a aac -b:a 32k \
  -movflags +faststart silent.m4a
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -ar 8000 -c:a pcm_s16le silent.wav
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -ar 8000 -c:a pcm_s16be silent.aiff
# ffmpeg always stamps an encoder tag; strip it so the fixtures start untagged (needs mutagen).
python - <<'PY'
from mutagen.flac import FLAC
from mutagen.aiff import AIFF
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

FLAC("silent.flac").delete()
ID3("silent.mp3").delete("silent.mp3")
for cls, name in ((OggVorbis, "silent.ogg"), (OggOpus, "silent.opus"), (MP4, "silent.m4a")):
    audio = cls(name)
    audio.delete()
    audio.save()
for cls, name in ((WAVE, "silent.wav"), (AIFF, "silent.aiff")):
    audio = cls(name)
    if audio.tags is not None:
        audio.delete()
PY
