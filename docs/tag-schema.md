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

Extensions: `.flac`; `.ogg`/`.oga` (Vorbis only, not Ogg FLAC or Speex); `.opus`; `.mp3`; `.wav`; `.aif`/`.aiff`
(ID3 tags in the container: WAV `LIST INFO` tags are not read or written); `.m4a`.
Not supported yet: WavPack, APE, WMA, DSF, `.mp4`/`.m4b`.

## Write behaviour

- Only fields named in a `TagPatch` change; unknown tags, artwork and other frames are preserved.
- Legacy aliases (`YEAR`, `TOTALTRACKS`, ...) are removed when their field is written.
- Writing any of a track/disc number or total rewrites both, normalizing `3/12`-style values.
- Files are written via a same-directory temp copy, read back and verified, then renamed
  over the original. A failure leaves the original untouched.
- ID3: new tags are v2.4 (UTF-8, true multi-value). Existing v2.3 files stay v2.3, where
  multiple values are joined with `/` and read back as one string (format limitation).
- ID3 and MP4 cannot store a total without a number; that patch is rejected.
