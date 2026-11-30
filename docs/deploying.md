# Deploying

Overture is one process (web server, background worker and filesystem watcher) with a SQLite file in
`OVERTURE_DATA_DIR`. Run **one** instance per library: the job queue, write lock and login throttle live in
that process.

## Docker Compose

`docker-compose.yml` in the repository root is the starting point. Things to get right:

- **Mount the same music directory as your music server**, writable for Overture, and run the container as the user
  that owns the files (`user: "1000:1000"`). A tag write replaces the file with a new one, which the
  container user then owns; mode bits are copied, but ownership cannot be (unless root).
- **Put `OVERTURE_BACKUP_DIR` on the same filesystem as the music** if you want backups: they are hard links
  (free until the file is rewritten); across filesystems they become full copies.
- **Docker on macOS (Colima, Docker Desktop, OrbStack): set `OVERTURE_WATCH_FORCE_POLLING=true`.** File
  change events from the Mac do not reach the Linux VM, so the filesystem watcher never sees edits made
  outside the container (tested with Colima + virtiofs: an outside edit was missed without polling and
  picked up in 2 s with `OVERTURE_WATCH_POLL_SECONDS=2`). Edits made *through* Overture are unaffected.
  On a Linux host with a local disk this is not needed.
- Port 8000 busy? Change the left side of `ports:` (for example `"8765:8000"`).
- Create your account with `OVERTURE_ADMIN_USER` / `OVERTURE_ADMIN_PASSWORD` in `.env` (or read the
  one-time setup code from `docker compose logs overture` on first start).

## HTTPS and reverse proxies

Overture speaks plain HTTP. Anything beyond localhost or a trusted LAN should sit behind a proxy that
terminates TLS, because login cookies and passwords cross the wire.

Tell uvicorn to trust the proxy's `X-Forwarded-*` headers, so the login throttle sees real client addresses
and cookies get the `Secure` flag:

```sh
overture serve --host 0.0.0.0 --proxy-headers            # trusts 127.0.0.1 only
FORWARDED_ALLOW_IPS=172.18.0.0/16 overture serve --proxy-headers   # a Docker network, say
```

If the proxy does not send `X-Forwarded-Proto`, force the flag with `OVERTURE_COOKIE_SECURE=true`.

### Caddy

```
music-tags.example.com {
    reverse_proxy overture:8000
}
```

### nginx

```nginx
location / {
    proxy_pass         http://overture:8000;
    proxy_set_header   Host $host;
    proxy_set_header   X-Forwarded-For $remote_addr;
    proxy_set_header   X-Forwarded-Proto $scheme;
    proxy_buffering    off;            # the job progress stream (SSE) must not be buffered
    proxy_read_timeout 1h;
    client_max_body_size 20m;          # cover uploads are limited to 16 MB
}
```

### Authentication at the proxy

If you already put Authelia, Authentik or similar in front, you can set `OVERTURE_AUTH_ENABLED=false`.
Everyone who can reach the port is then trusted with full access, so make sure **only** the proxy can reach it
(bind to the Docker network, firewall the port). Overture logs a warning at startup in this mode.

## systemd (without Docker)

```ini
[Unit]
Description=Overture
After=network.target

[Service]
User=music
EnvironmentFile=/etc/overture.env
WorkingDirectory=/opt/overture
ExecStart=/opt/overture/.venv/bin/overture serve --host 127.0.0.1 --port 8000 --proxy-headers
Restart=on-failure
# the service writes tags into the library and its own data directory only
ProtectSystem=strict
ReadWritePaths=/srv/music /var/lib/overture
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

`/etc/overture.env` holds the `OVERTURE_*` variables (see `.env.example`).

## Operating notes

- **Backups of Overture itself:** the SQLite file and `artwork/` under `OVERTURE_DATA_DIR`. The track index
  is rebuilt by a scan, but changeset history (undo) and users are not; copy the database while the server is
  stopped, or use `sqlite3 overture.db ".backup copy.db"`.
- **Upgrading:** pull, `pip install -e .` (or rebuild the image) and restart; migrations run at startup. Some
  upgrades re-read every file once on the next scan (the log and the Jobs tab show it).
- **Lost admin password:** `overture user passwd NAME` works while the server is stopped or running.
- **Large libraries on network shares:** set `OVERTURE_WATCH_FORCE_POLLING=true` and/or
  `OVERTURE_FULL_SCAN_INTERVAL_MINUTES=60`, and raise `fs.inotify.max_user_watches` for local disks with very
  many folders (see the watcher notes in [architecture.md](architecture.md)).
- **Health check:** `GET /api/health` (no login) returns `{"status": "ok"}`; the Docker image uses it.

## Public demo

`OVERTURE_DEMO=true` turns an instance into a public demo: at start the data folder and the first
library folder are wiped and filled with a made-up library (silent FLAC files, drawn covers, and some
deliberate flaws for the audit and matching to find). MusicBrainz, the Cover Art Archive and the cover
search are replaced by stand-ins that answer from the same made-up catalogue, so nothing leaves the
server. Settings, accounts, uploads and song identification are refused, and every
`OVERTURE_DEMO_RESET_MINUTES` (default 60) the library and the database are put back as they were.
Combine it with `OVERTURE_AUTH_ENABLED=false` so visitors need no account. Never point it at real music:
the library folder is deleted at start.

`render.yaml` deploys it on Render's free plan (no card needed): in Render choose New → Blueprint and
pick the repository. A free service sleeps after 15 minutes without visitors and takes about a minute to
wake; it starts with a fresh library every time.
