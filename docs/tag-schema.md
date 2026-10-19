# Canonical tag schema

Defined by `TrackTags` (`src/overture/domain/models.py`); validation in `domain/schema.py`.
Empty strings and lists mean "no value". `compilation` is `true` or absent ("no" removes the tag); a compilation without an album artist is grouped as "Various Artists". `date` is `YYYY`, `YYYY-MM` or `YYYY-MM-DD`.
MusicBrainz IDs are validated as UUIDs.

| Field | FLAC, Ogg Vorbis, Opus (Vorbis comment) | MP3, WAV, AIFF (ID3v2) | M4A (MP4 atoms) |
|---|---|---|---|
| `title` | `TITLE` | `TIT2` | `©nam` |
| `artists` (list) | `ARTIST` (repeated) | `TPE1` | `©ART` |
| `album` | `ALBUM` | `TALB` | `©alb` |
| `album_artists` (list) | `ALBUMARTIST` (reads `ALBUM ARTIST`) | `TPE2` | `aART` |
| `genres` (list) | `GENRE` (repeated) | `TCON` (numeric refs resolved on read) | `©gen` |
| `composers` (list) | `COMPOSER` | `TCOM` | `©wrt` |
| `comment` | `COMMENT` (reads `DESCRIPTION`) | first `COMM` frame | `©cmt` |
| `compilation` | `COMPILATION=1` | `TCMP` = 1 | `cpil` |
| `track_number` / `track_total` | `TRACKNUMBER` / `TRACKTOTAL` (reads `TOTALTRACKS`, `n/total`) | `TRCK` as `n/total` | `trkn` pair |
| `disc_number` / `disc_total` | `DISCNUMBER` / `DISCTOTAL` (reads `TOTALDISCS`, `n/total`) | `TPOS` as `n/total` | `disk` pair |
| `date` | `DATE` (reads `YEAR`) | `TDRC` (`TYER`/`TDAT` in v2.3) | `©day` |
| `musicbrainz_recordingid` | `MUSICBRAINZ_TRACKID` | `UFID:http://musicbrainz.org` | `----:com.apple.iTunes:MusicBrainz Track Id` |
| `musicbrainz_albumid` | `MUSICBRAINZ_ALBUMID` | `TXXX:MusicBrainz Album Id` | `----:com.apple.iTunes:MusicBrainz Album Id` |
| `cover` (SHA-1 of the image) | FLAC picture block, type 3; Ogg/Opus: base64 `METADATA_BLOCK_PICTURE` | `APIC`, type 3 | first `covr` item |

Other formats use the same canonical fields with these keys:

| Field | APEv2 (WavPack `.wv`, Monkey's `.ape`, Musepack `.mpc`) | Windows Media (`.wma`) |
|---|---|---|
| `title` | `Title` | `Title` |
| `artists` (list) | `Artist` (NUL-separated) | `Author` (repeated) |
| `album` | `Album` | `WM/AlbumTitle` |
| `album_artists` (list) | `Album Artist` (reads `AlbumArtist`) | `WM/AlbumArtist` |
| `genres` (list) | `Genre` | `WM/Genre` |
| `composers` (list) | `Composer` | `WM/Composer` |
| `comment` | `Comment` | `Description` |
| `compilation` | `Compilation` = 1 | `WM/IsCompilation` |
| `track_number` / `track_total` | `Track` as `n/total` | `WM/TrackNumber` / `TotalTracks` |
| `disc_number` / `disc_total` | `Disc` as `n/total` | `WM/PartOfSet` as `n/total` |
| `date` | `Year` (reads `Date`) | `WM/Year` |
| `musicbrainz_recordingid` / `_albumid` | `MUSICBRAINZ_TRACKID` / `MUSICBRAINZ_ALBUMID` | `MusicBrainz/Track Id` / `MusicBrainz/Album Id` |
| `cover` | binary item `Cover Art (Front)` | `WM/Picture`, type 3 |

## Supported extensions

| Extension | Container | Tags | Tested with |
|---|---|---|---|
| `.flac` | FLAC | Vorbis comments | fixture |
| `.ogg` `.oga` | Ogg Vorbis (not Ogg FLAC, Speex) | Vorbis comments | fixture |
| `.opus` | Ogg Opus | Vorbis comments | fixture |
| `.mp3` `.mp2` | MPEG audio | ID3v2.3 / 2.4 | fixtures |
| `.m4a` `.m4b` `.m4p` | MP4 (AAC, ALAC) | MP4 atoms | fixtures (`.m4b` reuses the M4A stream) |
| `.wav` `.aif` `.aiff` | RIFF / AIFF | ID3 chunk (WAV `LIST INFO` is not read or written) | fixtures |
| `.tta` | True Audio | ID3 | fixture |
| `.dsf` | DSD (DSF) | ID3 | a hand-built empty stream |
| `.wv` | WavPack | APEv2 | fixture |
| `.ape` `.mpc` | Monkey's Audio, Musepack | APEv2 | **not tested**: no encoder to make a file; shares the WavPack code |
| `.wma` | Windows Media (ASF) | ASF attributes | fixture |

Not supported: DSDIFF (`.dff`), Speex, OptimFROG, TAK, raw `.aac`, `.mp4` video files. Files in an
unsupported format are ignored by the scanner (not reported).

## Write behaviour

- Only fields named in a `TagPatch` change; unknown tags, artwork and other frames are preserved.
- Legacy aliases (`YEAR`, `TOTALTRACKS`, ...) are removed when their field is written.
- Writing any of a track/disc number or total rewrites both, normalizing `3/12`-style values.
- Files are written via a same-directory temp copy, read back and verified, then renamed
  over the original. A failure leaves the original untouched.
- ID3: new tags are v2.4 (UTF-8, true multi-value). Existing v2.3 files stay v2.3, where
  multiple values are joined with `/` and read back as one string (format limitation).
- ID3 and MP4 cannot store a total without a number; that patch is rejected.
