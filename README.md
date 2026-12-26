[![Tests and image](https://github.com/PhysioGit24/Alloc/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/PhysioGit24/Alloc/actions/workflows/tests.yml)

<img src="app/static/icon.svg" width="72" alt="">

# Alloc

**A self-hosted savings dashboard for households in Israel.** Passkeys instead of passwords, a locked-down container, and a deployment guide for encrypted storage, private network access and encrypted backups.

<img src="docs/images/overview.png" width="640" alt="The overview page with made-up demo data: total savings, a one-year chart and the menu">

*Made-up demo data, from [`scripts/seed_demo.py`](scripts/seed_demo.py).*

- **Problem:** a household's savings sit in several places (bank, broker, Keren Hishtalmut, pension), so it's hard to see the whole picture and decide together where this month's money goes.
- **Who it's for:** a household in Israel that plans its savings once a month. One household per installation.
- **Why self-hosted:** a complete list of what a family owns is sensitive. It stays on your own server, and the app never asks for a bank or broker password. You can optionally connect [RiseUp](#riseup-optional) for a suggested monthly amount; it is off until you do.

## Security design

**In every installation**

| Control | What it does | Where |
| --- | --- | --- |
| Passkeys only | WebAuthn sign-in that requires Face ID, a fingerprint or the device PIN. No passwords exist. A new person needs a one-time invite made on the server. | [`app/auth.py`](app/auth.py) |
| Server-side sessions | Random tokens, stored only as SHA-256 hashes. They expire after 12 hours, and signing out deletes them. Invite codes are stored as hashes too. | [`app/auth.py`](app/auth.py) |
| Rate limit | Sign-in pauses after 10 failed attempts from one address, or 30 in all, within 15 minutes. | [`app/auth.py`](app/auth.py) |
| Locked-down containers | Read-only filesystem, `/tmp` in memory, all Linux capabilities dropped, `no-new-privileges`, and a user that isn't root. | [`docker-compose.yml`](docker-compose.yml), [`Dockerfile`](Dockerfile) |
| Closed by default | The port is open to the server itself (`127.0.0.1`) and nothing else. | [`docker-compose.yml`](docker-compose.yml) |
| Browser defences | Strict Content-Security-Policy, same-origin check on every change, host check against DNS rebinding, `SameSite=strict` cookies. | [`app/main.py`](app/main.py) |
| History that can't be edited | Database triggers refuse to change or delete balances, approved months and the activity log. | [`app/db.py`](app/db.py) |

**Added by the [server setup guide](deploy/SETUP.md)** (the quick start below doesn't include these)

| Control | What it does | Where |
| --- | --- | --- |
| Encrypted data volume | The database lives in a LUKS2 volume, locked after each reboot. The app refuses to start while it's locked. | [`setup-encrypted-volume.sh`](deploy/setup-encrypted-volume.sh), [`unlock.sh`](deploy/unlock.sh) |
| Private network only | Reached over HTTPS inside your Tailscale network, with an example rule that lets only two people in. | [`tailscale-acl.example.hujson`](deploy/tailscale-acl.example.hujson) |
| Encrypted backups | The off-site copy: restic encrypts each nightly backup before it leaves the server. Keeps 30 daily and 24 monthly copies. The app's own daily copies are not encrypted. | [`backup.sh`](deploy/backup.sh) |

### Threat model

**What's at stake:** names, account and fund names, balances, goals and every past decision. No bank or broker passwords, and no way to move money. If you connect RiseUp (optional, off until connected), the server also holds an encrypted code that can read the household's RiseUp balances and budget until it expires (30 days at most) or you revoke it at RiseUp. The encryption key comes from the app's secret key, so the encryption protects a copied database or backup, as long as the key wasn't copied with it (by default the key is a file next to the database). It doesn't protect a server someone has taken over.

This assumes the server setup guide was followed.

| Attacker | What stops them | What's left |
| --- | --- | --- |
| Someone on the internet | No public port: the app is reachable only through Tailscale. Behind that, a passkey. | Someone who takes over your Tailscale account reaches the sign-in page, not the data. |
| A device on the same network | The app listens on `127.0.0.1`, so the home network can't reach it. The Tailscale rule limits who can. | Tailscale's default rule allows everyone in your network. Remove it, or the example rule limits nothing. |
| A stolen disk | The database is in the LUKS volume, and backups are encrypted. | The restic password file sits outside that volume, so a thief who also gets the backup can read it. With automatic TPM unlock, stealing the whole machine is enough. |
| A lost laptop or phone | A passkey needs the device's own unlock. Sessions end within 12 hours. | Remove its passkey under Settings, Your passkeys: that signs the device out at once. Also remove the device from Tailscale. |

**Out of scope:** someone with root or Docker access to the server, malware on a device you're signed in on, a compromised passkey provider, and one household member hiding things from the other (both see everything).

> **This app follows the rules and targets you set. It is not investment, tax or pension advice.** The calculator, tax figures and projections are estimates based on what you type and on public data that can be late or wrong. Check anything that matters before you act on it.

## Lost every device

A signed-in member can make a recovery link for the other one (Settings, Your passkeys). If nobody can sign in, create a one-time link on the server, then open it on the new device:

```bash
docker compose exec app python -m app.cli invite <name>
```

Then remove the lost devices' passkeys under Settings, Your passkeys.

## What it does

- **First-time setup**: goals, comfort with drops, your own split of stocks, bonds and cash, then accounts and funds.
- **Monthly session**: update balances, decide where this month's savings go, see what to buy, and approve. Either of you can approve, and an approved month is locked.
- **Accounts**: each fund by its Tel Aviv Stock Exchange number or ticker, with units, target share and gain since you bought it.
- **Import from a broker file**: upload Excellence's transactions (and holdings) export to set up funds with every purchase, after a preview.
- <a id="riseup-optional"></a>**RiseUp (optional)**: connect your RiseUp account under Settings, and one tap in the monthly session suggests how much can be put aside, with the calculation shown. You confirm or change it. Connecting needs a passkey sign-in.
- **Calculator**: splits new money between funds to move towards the targets you set.
- **Goals**: what each goal needs a month, and what early retirement would take by the rule of 300.
- **Net worth, returns and exposure**: after-tax estimate, money-weighted returns next to the S&P 500, and exposure by country, sector, currency and more.
- **Pension and Keren Hishtalmut**: monthly returns from Gemel-Net and Pensia-Net, and a retirement projection.
- **Year-end summary** with a tax-filing checklist.

## Run it

You need [Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or later. In an empty folder:

```bash
curl -O https://raw.githubusercontent.com/PhysioGit24/Alloc/main/docker-compose.yml
docker compose up -d
docker compose exec app python -m app.cli invite Alex
```

The last command prints a one-time link. Open it on the same computer to create your passkey, and setup starts. Run `invite` again with another name for a second person.

That's all: prices update by themselves once a day (anything that fails is retried hourly), and your data stays in a Docker volume on your computer.

- **Update:** `docker compose pull && docker compose up -d`
- **Back up:** happens by itself once a day. Copy one somewhere else now and then: see [Backups and restore](#backups-and-restore).
- **Use it from your phone:** it needs an HTTPS address. [deploy/SETUP.md](deploy/SETUP.md) does that with Tailscale, and covers an encrypted data volume and nightly backups.
- **Change a setting:** copy [.env.example](.env.example) to `.env` next to `docker-compose.yml`.
- **Build it yourself:** `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`

## Backups and restore

This is for the version that runs with Docker. On a phone, see the next section.

**What runs by itself.** Once a day the `prices` service writes a checked copy of the database to `/data/backup` inside the container, named `alloc-YYYY-MM-DD.db`. It keeps the last 7 days, 4 weeks and 12 months. Settings shows the last good one, and the Overview warns you when it is more than 2 days old, when a copy fails, or when the disk is almost full.

**Keep one somewhere else.** A copy on the same disk doesn't survive that disk. Use the download in Settings (the full database, or CSV files to read elsewhere; it asks you to sign in with your passkey again), or:

```bash
docker compose exec app ls /data/backup
docker compose cp app:/data/backup/alloc-YYYY-MM-DD.db .
```

Copies and downloads are not encrypted: anyone who has one can read all your data.

**Restore.** Only into an empty app, so nothing is ever overwritten. On a new install, before anyone registers, in the folder that holds your copy:

```bash
docker compose exec -T app sh -c 'cat > /tmp/restore.db && python -m app.cli restore /tmp/restore.db; s=$?; rm -f /tmp/restore.db; exit $s' < alloc-YYYY-MM-DD.db
docker compose restart app
```

Your old passkeys work if the app has the same address. A restore also brings back passkeys removed after that copy was made, so check Settings, Your passkeys, and remove any you don't recognise or no longer have. If the address changed, run `docker compose exec app python -m app.cli invite <name>` with a name from the backup. The secret key is not part of a backup, so with a new key, connect RiseUp again.

**Go back to a copy.** For an app that already has data, after a bad import or a damaged database. Everything entered after that copy is gone from the app. Stop it, move the current database aside, load the copy and start again (`docker compose run --rm --no-deps app ls /data/backup` lists the copies):

```bash
docker compose stop
docker compose run --rm --no-deps app sh -c 'd=/data/aside-$(date +%Y%m%d-%H%M%S); mkdir "$d" && for f in /data/finance.db /data/finance.db-wal /data/finance.db-shm; do [ ! -e "$f" ] || mv "$f" "$d/"; done; ls -d "$d"'
docker compose run --rm --no-deps app python -m app.cli restore /data/backup/alloc-YYYY-MM-DD.db
docker compose up -d
```

The secret key and the copies stay where they are. The second command prints the folder that now holds the old database. Once the app shows what you expect, delete it: `docker compose run --rm --no-deps app rm -r /data/aside-...` with that name. Never use `docker compose down -v` for any of this: it deletes the volume, and the copies in it. A restore also brings back passkeys removed after that copy was made, so check Settings, Your passkeys, and remove any you don't recognise or no longer have.

**Try it once.** This loads a copy into a throwaway database, prints the row counts and leaves your data alone:

```bash
docker compose exec -T app sh -c 'cat > /tmp/restore.db && FD_DB_PATH=/tmp/drill/finance.db python -m app.cli restore /tmp/restore.db; s=$?; rm -rf /tmp/restore.db /tmp/drill; exit $s' < alloc-YYYY-MM-DD.db
```

**Another disk for the daily copies.** Mount it in both `app` and `prices`, and let uid 10001 write to it (`sudo chown 10001:10001 /mnt/usb/alloc`). The commands above then use `/backup` where they say `/data/backup`. In `docker-compose.override.yml`:

```yaml
services:
  app:
    environment: { FD_BACKUP_DIR: /backup }
    volumes: ["/mnt/usb/alloc:/backup"]
  prices:
    environment: { FD_BACKUP_DIR: /backup }
    volumes: ["/mnt/usb/alloc:/backup"]
```

## On a phone, without a server

The same app can also run inside the phone's browser, with nothing to install on a computer. Your data stays on that phone, encrypted, and is opened with a passphrase or with the phone's own unlock. After the first visit it opens without a network. Download a backup from Settings now and then: there is no other copy.

**Prices** need a small relay (below), because a browser can't ask the price sources directly. With one, you add a fund by its number or ticker and units, broker files and setup work as in the server version, and prices, fund returns and exchange rates update once a day when the app is opened (fund fees aren't fetched). Without a network the last prices stay, with their date.

Without a relay, nothing is looked up: type each fund's name and balance by hand, and a broker file can't save a fund in a foreign currency.

What it can't do yet:

- No sharing between two people or two devices.
- No RiseUp and no phone notifications.

### The relay

`relay/server.mjs` passes encrypted traffic between the phone and the price sources listed in `relay/hosts.mjs`, on port 443, and nowhere else. [PRIVACY.md](PRIVACY.md) says what it can see.

```bash
cd relay && npm ci
RELAY_ORIGINS=https://app.example.com npm start
```

| Variable | Meaning |
|---|---|
| `RELAY_ORIGINS` | Addresses the app is served from, separated by commas. Anything else is refused, so with none set nothing connects. |
| `PORT`, `HOST` | Where it listens. Default `8787` on `127.0.0.1`. |
| `RELAY_IP_HEADER` | Needed behind a reverse proxy, for example `x-forwarded-for`: otherwise every visitor has the proxy's address and they share one visitor's limits. The last value in the header is used, so the proxy must set or append it. Leave it unset without a proxy, or a visitor could make up an address. |

The relay itself speaks plain `ws://`. A page served over HTTPS needs a `wss://` address, so put a reverse proxy with a certificate in front of it. Then build the phone version with that address:

```bash
FD_RELAY_URL=wss://relay.example.com python web/build.py
```

It has to be served from the root of an HTTPS address, and there is no public address yet ([the plan](docs/plans/deployment.md)). To build and check it (the build needs Docker):

```bash
python web/build.py                                      # writes web/dist
cd web && npm ci && npx playwright install chromium && cd ..
node web/check.js
```

It is built with [Pyodide](https://pyodide.org) (MPL-2.0).

## Privacy

- Your data is one SQLite file on your server. There is no analytics, and the browser loads nothing from other sites.
- The server asks public sources for prices, so those sites see which funds it asks about, but not your units or amounts.
- RiseUp is optional and off until connected. The server then calls `input.riseup.co.il`, only when you connect and when you tap "Suggest from RiseUp".
- Phone notifications are off unless you set them up, and never contain amounts or account names.

See [PRIVACY.md](PRIVACY.md) for the full list and its limits. The app links to its privacy policy, terms, cookie and accessibility pages (drafts for now) before sign-in and in Settings.

## Data sources

Bank of Israel, the Central Bureau of Statistics and data.gov.il (Gemel-Net, Pensia-Net) publish open data. Yahoo Finance and Tel Aviv Stock Exchange prices come from the addresses behind their websites, which can change without notice. If you connect RiseUp, your own balance forecast and budget come from its API at `input.riseup.co.il`. Check their terms before using this for anything beyond your own household. The index weights on the Exposure page are typed in from fund factsheets and dated in `app/makeup.py`.

## Development

Python 3.13.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
FD_SECRET_KEY=dev FD_DB_PATH=/tmp/fd-dev.db .venv/bin/uvicorn app.main:app --reload --port 8080
```

To try it with made-up data, fill a new database before starting the app:

```bash
export FD_SECRET_KEY=dev FD_DB_PATH=/tmp/fd-demo.db
.venv/bin/python -m scripts.seed_demo
.venv/bin/python -m app.cli invite "Demo One"     # prints the sign-in link
.venv/bin/uvicorn app.main:app --port 8080
```

- The server is Python (FastAPI, Jinja2, SQLite), with no JavaScript framework and no build step.
- Money is integer agorot everywhere, never floats.
- Dependencies are listed in `requirements*.in`. After changing one, regenerate the hashed lock file on Python 3.13: `pip-compile --allow-unsafe --generate-hashes --strip-extras -o requirements.txt requirements.in`, and the same for `requirements-dev`.
- The schema is in `app/db.py` and is applied on every start, so changes must be additive.
- No inline scripts or styles: the security policy blocks them.

## Licence

[AGPL-3.0](LICENSE). You can use, change and share it. If you run a changed version for other people, you must offer them its source code. The fonts in `app/static/fonts` are under the SIL Open Font License.
