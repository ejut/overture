# Canonical tag schema

Defined by `TrackTags` (`src/overture/domain/models.py`); validation in `domain/schema.py`.
Empty strings and lists mean "no value". `date` is `YYYY`, `YYYY-MM` or `YYYY-MM-DD`.
MusicBrainz IDs are validated as UUIDs.

| Field | FLAC (Vorbis comment) | MP3 (ID3v2) |
|---|---|---|
| `title` | `TITLE` | `TIT2` |
| `artists` (list) | `ARTIST` (repeated) | `TPE1` |
| `album` | `ALBUM` | `TALB` |
| `album_artists` (list) | `ALBUMARTIST` (reads `ALBUM ARTIST`) | `TPE2` |
| `genres` (list) | `GENRE` (repeated) | `TCON` (numeric refs resolved on read) |
| `track_number` / `track_total` | `TRACKNUMBER` / `TRACKTOTAL` (reads `TOTALTRACKS`, `n/total`) | `TRCK` as `n/total` |
| `disc_number` / `disc_total` | `DISCNUMBER` / `DISCTOTAL` (reads `TOTALDISCS`, `n/total`) | `TPOS` as `n/total` |
| `date` | `DATE` (reads `YEAR`) | `TDRC` (`TYER`/`TDAT` in v2.3) |
| `musicbrainz_recordingid` | `MUSICBRAINZ_TRACKID` | `UFID:http://musicbrainz.org` |
| `musicbrainz_albumid` | `MUSICBRAINZ_ALBUMID` | `TXXX:MusicBrainz Album Id` |

## Write behaviour

- Only fields named in a `TagPatch` change; unknown tags, artwork and other frames are preserved.
- Legacy aliases (`YEAR`, `TOTALTRACKS`, ...) are removed when their field is written.
- Writing any of a track/disc number or total rewrites both, normalizing `3/12`-style values.
- Files are written via a same-directory temp copy, read back and verified, then renamed
  over the original. A failure leaves the original untouched.
- ID3: new tags are v2.4 (UTF-8, true multi-value). Existing v2.3 files stay v2.3, where
  multiple values are joined with `/` and read back as one string (format limitation).
- ID3 cannot store a total without a number; that patch is rejected.
