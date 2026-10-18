# Navidrome setup

Overture edits tags in the files, then asks Navidrome to rescan through the Subsonic API.
It never reads or writes Navidrome's database.

## 1. Share the library

Overture and Navidrome must see the same files. Mount the music directory in both, and give
Overture write access (Navidrome only needs read):

```yaml
services:
  navidrome:
    volumes: ["/srv/music:/music:ro"]
  overture:
    volumes: ["/srv/music:/music", "overture-data:/data"]
    environment:
      OVERTURE_LIBRARY_ROOTS: /music
```

Paths inside the containers can differ; Overture only needs its own view of the files.

## 2. Credentials

Create a Navidrome user for Overture and set the variables below. Recent Navidrome versions only
let **administrators** call the Subsonic `startScan`, so use an admin account (or a dedicated admin
user) if `POST /api/integrations/navidrome/rescan` answers "not authorized". `/test` (a plain
`ping`) works for any user, so it will not reveal this; use `/rescan` to check.

```
OVERTURE_NAVIDROME_URL=http://navidrome:4533
OVERTURE_NAVIDROME_USER=overture
OVERTURE_NAVIDROME_PASSWORD=...
```

Authentication uses Subsonic token auth (salted MD5 token); the password is never put on the
wire. Use HTTPS if Navidrome is reached over an untrusted network.

Check it with `POST /api/integrations/navidrome/test`.

## 3. Rescan behavior

- After every apply or undo job, Overture requests a rescan, **debounced**:
  it fires `OVERTURE_RESCAN_DEBOUNCE_SECONDS` (default 5) after the last request, and at most
  60 s after the first, so several quick edits cost one scan.
- It asks for a quick (incremental) scan. Changed files are noticed because the atomic
  replace updates the folder's modification time.
- Index-only scans (`POST /api/jobs/scan`) do not notify Navidrome; no files changed.
- `POST /api/integrations/navidrome/rescan` triggers one immediately;
  `GET /api/integrations/navidrome` shows whether one is pending and the last outcome.
- A failed rescan is logged and reported there; it never fails the apply.
- A rescan still pending when Overture shuts down is dropped; Navidrome picks the change up
  at its next scheduled scan (`ND_SCANSCHEDULE`).

## Renaming files

Tag edits keep the file where it is, so Navidrome sees the same track with new metadata. **Renaming or moving
files** (Batch tools → *Rename files from tags*) is different: depending on the Navidrome version, a file at a
new path can be treated as a new track, and play counts, ratings, stars and playlist entries of the old one
are lost. If you rely on those, rename before you start listening, or test on a copy first.
