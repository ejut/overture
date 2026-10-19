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
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a wavpack silent.wv
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a tta silent.tta
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a wmav2 silent.wma
ffmpeg -y -loglevel error $SRC -map_metadata -1 -flags:a +bitexact -c:a mp2 -b:a 32k silent.mp2
# ffmpeg always stamps an encoder tag; strip it so the fixtures start untagged (needs mutagen).
python - <<'PY'
from mutagen.flac import FLAC
from mutagen.aiff import AIFF
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.asf import ASF
from mutagen.wave import WAVE
from mutagen.wavpack import WavPack

FLAC("silent.flac").delete()
ID3("silent.mp3").delete("silent.mp3")
for cls, name in ((OggVorbis, "silent.ogg"), (OggOpus, "silent.opus"), (MP4, "silent.m4a")):
    audio = cls(name)
    audio.delete()
    audio.save()
for cls, name in ((WavPack, "silent.wv"), (ASF, "silent.wma")):
    audio = cls(name)
    if audio.tags is not None:
        audio.tags.clear()
        audio.save()
for cls, name in ((WAVE, "silent.wav"), (AIFF, "silent.aiff")):
    audio = cls(name)
    if audio.tags is not None:
        audio.delete()
PY

# No encoder writes DSD, so build empty but valid one-channel DSD64 streams by hand (DSF and DSDIFF).
python - <<'PY'
import struct

dsd = b"DSD " + struct.pack("<QQQ", 28, 28 + 52 + 12, 0)
fmt = b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 1, 1, 2822400, 1, 0, 4096, 0)
data = b"data" + struct.pack("<Q", 12)
open("silent.dsf", "wb").write(dsd + fmt + data)
PY
python - <<'PY'
import struct


def chunk(cid, payload):
    pad = b"\x00" if len(payload) % 2 else b""
    return cid + struct.pack(">Q", len(payload)) + payload + pad


prop = chunk(
    b"PROP",
    b"SND "
    + chunk(b"FS  ", struct.pack(">I", 2822400))
    + chunk(b"CHNL", struct.pack(">H", 1) + b"C   ")
    + chunk(b"CMPR", b"DSD " + bytes([14]) + b"not compressed" + b"\x00"),
)
body = b"DSD " + chunk(b"FVER", struct.pack(">I", 0x01050000)) + prop + chunk(b"DSD ", b"")
open("silent.dff", "wb").write(b"FRM8" + struct.pack(">Q", len(body)) + body)
PY
