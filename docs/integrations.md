# Other sources of metadata and cover art

MusicBrainz and the Cover Art Archive are always available (see the README for the contact details
MusicBrainz asks for). These are optional. Each is switched on under **Settings → Integrations**.

| Source | What it adds | Needs |
|---|---|---|
| **Discogs** | A second source of releases in the Match dialog: titles, artists, date, track numbers and **genres and styles** (the record label and catalogue number are shown, not written: tags have no field for them). Better than MusicBrainz for some electronic and older releases. | A personal access token from discogs.com/settings/developers |
| **AcoustID** | Identifies songs **by how they sound**, so untagged or badly tagged files can be named. Shows the recording, artists and the releases it appears on; you choose what to take. | An application key from acoustid.org/new-application, and the `fpcalc` program (Chromaprint) on the machine that runs Overture. The Docker image includes it; on macOS `brew install chromaprint`. |
| **Apple Music** | Covers from the iTunes catalogue (up to 1200 px) in the cover picker. | Nothing |
| **Deezer** | Covers from Deezer (1000 px) in the cover picker. | Nothing |
| **Fanart.tv** | Fan-submitted album covers, found through the MusicBrainz release group. | A personal API key from fanart.tv |

Notes:

- A Discogs release never writes a MusicBrainz id: the "MusicBrainz IDs" choice is ignored for it.
- Discogs allows about 60 requests a minute and AcoustID 3 a second; Overture spaces requests out.
  Answers are cached like MusicBrainz's.
- The cover picker downloads each candidate into the artwork store (shrunk to 1000 px, as JPEG) so
  you see real thumbnails. Only the services' own image hosts are contacted.
- Lyrics are not planned.
