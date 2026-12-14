# Self-hosting

Fly is meant to sit behind a reverse proxy on a small Linux server (a Raspberry Pi is plenty). These steps assume
Debian or Ubuntu, systemd and nginx, with the app in `/opt/fly` and served at `https://example.com/fly/`. Change the
paths and names to suit.

## Install

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin fly
sudo git clone https://github.com/sbd1017/fly /opt/fly
cd /opt/fly
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo install -d -m 0700 -o fly -g fly var
```

Set the passphrase. It is typed at a hidden prompt and only a salted scrypt hash is stored (`var/entrance.json`):

```bash
sudo -u fly env FLY_ENV=production FLY_DATA_DIR=/opt/fly/var .venv/bin/python -m fly.cli set-phrase
```

## systemd

Copy `deploy/fly.service`, `deploy/fly-backup.service` and `deploy/fly-backup.timer` to `/etc/systemd/system/`. Edit
`FLY_PUBLIC_ORIGINS` in `fly.service` to the address you will open it at (scheme and host, no path), then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now fly fly-backup.timer
```

The service listens on 127.0.0.1:8784 and the unit blocks all other network access, because the app never needs it.
Database migrations run on start.

## nginx

`deploy/nginx-fly.conf` has the rate limits (http context), the `/fly/` locations (server context) and the proxy
settings snippet. Put each part in the right place, then `sudo nginx -t` and `sudo systemctl reload nginx`. The app must be served under `/fly/`; the
base path is fixed in `fly/config.py`.

Check it: `https://example.com/fly/` should show the passphrase page, and any other path under `/fly/` should
redirect to it until you sign in.

## Settings

Environment variables read by `fly/config.py`:

| Variable | Default | |
|---|---|---|
| `FLY_ENV` | `production` | `development` allows plain http and seeding sample data |
| `FLY_DATA_DIR` | `./var` | database, evidence files, backups, passphrase hash |
| `FLY_HOST`, `FLY_PORT` | `127.0.0.1`, `8784` | |
| `FLY_PUBLIC_ORIGINS` | none | comma-separated origins allowed to send POST requests, e.g. `https://example.com` |
| `FLY_SECURE_COOKIES` | `1` | always on in production |
| `FLY_SITE_AUTH`, `FLY_SITE_AUTH_KEY_FILE` | off | trust a login done by the reverse proxy instead of the passphrase (below) |
| `FLY_DEMO` | off | public demo: no sign-in, nothing can be changed, only opens a database seeded by `fly.cli demo-seed` |

### Using your proxy's login instead of the passphrase

If nginx already puts its own login in front of the site, Fly can trust it. Set `FLY_SITE_AUTH=1` and give the app a
random secret of at least 32 characters, either with systemd `LoadCredential=site-auth-key:/path/to/key` or with
`FLY_SITE_AUTH_KEY_FILE`. nginx must then send `X-Fly-Site-Auth: <the same secret>` and `X-Site-User: owner` on
requests from a signed-in user. Requests without both still get the passphrase page.

## Updating

```bash
cd /opt/fly
sudo -u fly env FLY_ENV=production FLY_DATA_DIR=/opt/fly/var .venv/bin/python -m fly.cli backup
sudo git pull
sudo .venv/bin/pip install -r requirements.txt
sudo systemctl restart fly
```

## Backups

- `fly-backup.timer` writes a consistent copy of the database to `var/backups/` every night and keeps 30.
- `fly.cli backup` does the same by hand.
- **Data → Export → Full backup** (or `fly.cli export-json PATH`) gives one JSON file with all your records. Evidence
  files are not in it: copy `var/evidence/` as well.
- To restore a SQLite backup, stop the service, copy the file over `var/fly.sqlite3` (owned by `fly`, mode 0600) and
  start it again. `fly.cli restore-json PATH` loads a JSON backup into an empty database.
- `fly.cli check` runs SQLite's integrity and foreign-key checks and prints today's Schengen summary.

## Reference data

`fly/data/*.csv` is rebuilt with `tools/build_reference.py` from the OurAirports and OpenFlights downloads (it needs
timezonefinder, which the app itself doesn't). Airports and airlines you add by hand are kept when the files are
reloaded on start.
