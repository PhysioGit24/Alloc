[![Tests and image](https://github.com/PhysioGit24/family-finance/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/PhysioGit24/family-finance/actions/workflows/tests.yml)

# Family Finance

A self-hosted dashboard for a household's savings in Israel: goals, accounts and funds, a guided monthly session, and a retirement projection. You type your balances and units; the app follows public prices and fund returns. It runs on your own server and never asks for a bank or broker password.

It is built for one household per installation. Server-rendered Python (FastAPI, Jinja2, SQLite), with no JavaScript framework and no build step.

> **Not financial or tax advice.** The calculator, tax figures and projections are estimates based on what you type and on public data that can be late or wrong. Check anything that matters before you act on it.

## What it does

- **First-time setup**: goals, comfort with drops, your own split of stocks, bonds and cash, then accounts and funds.
- **Monthly session**: update balances, decide where this month's savings go, see what to buy, and approve together. An approved month is locked.
- **Accounts**: each fund by its Tel Aviv Stock Exchange number or ticker, with units, target share and gain since you bought it.
- **Calculator**: splits new money between funds to move towards the targets you set.
- **Goals**: what each goal needs a month, and what early retirement would take by the rule of 300.
- **Net worth, returns and exposure**: after-tax estimate, money-weighted returns next to the S&P 500, and exposure by country, sector, currency and more.
- **Pension and Keren Hishtalmut**: monthly returns from Gemel-Net and Pensia-Net, and a retirement projection.
- **Year-end summary** with a tax-filing checklist.

## Run it

You need [Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or later. In an empty folder:

```bash
curl -O https://raw.githubusercontent.com/PhysioGit24/family-finance/main/docker-compose.yml
docker compose up -d
docker compose exec app python -m app.cli invite Alex
```

The last command prints a one-time link. Open it on the same computer to create your passkey, and setup starts. Run `invite` again with another name for a second person.

That's all: prices update by themselves once a day, and your data stays in a Docker volume on your computer.

- **Update:** `docker compose pull && docker compose up -d`
- **Back up:** `docker compose exec app python -m app.cli backup /data/backup.db && docker compose cp app:/data/backup.db .`
- **Use it from your phone:** it needs an HTTPS address. [deploy/SETUP.md](deploy/SETUP.md) does that with Tailscale, and covers an encrypted data volume and nightly backups.
- **Change a setting:** copy [.env.example](.env.example) to `.env` next to `docker-compose.yml`.
- **Build it yourself:** `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`

## Privacy and security

- Passkeys only, with no passwords to leak. Sign-ins are kept on the server and last 12 hours at most.
- Your data is one SQLite file on your server. There is no analytics, and the browser loads nothing from other sites.
- The server asks public sources for prices, so those sites see which funds it asks about, but not your units or amounts.
- Balances, approved months and the activity log can't be changed afterwards; the database itself refuses.
- A strict Content-Security-Policy, same-origin checks, and a read-only container that doesn't run as root.

## Data sources

Bank of Israel, the Central Bureau of Statistics and data.gov.il (Gemel-Net, Pensia-Net) publish open data. Yahoo Finance and Tel Aviv Stock Exchange prices come from the addresses behind their websites, which can change without notice. Check their terms before using this for anything beyond your own household. The index weights on the Exposure page are typed in from fund factsheets and dated in `app/makeup.py`.

## Development

Python 3.13.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
FD_SECRET_KEY=dev FD_DB_PATH=/tmp/fd-dev.db .venv/bin/uvicorn app.main:app --reload --port 8080
```

- Money is integer agorot everywhere, never floats.
- Dependencies are listed in `requirements*.in`. After changing one, regenerate the hashed lock file on Python 3.13: `pip-compile --allow-unsafe --generate-hashes --strip-extras -o requirements.txt requirements.in`, and the same for `requirements-dev`.
- The schema is in `app/db.py` and is applied on every start, so changes must be additive.
- No inline scripts or styles: the security policy blocks them.

## Licence

[AGPL-3.0](LICENSE). You can use, change and share it. If you run a changed version for other people, you must offer them its source code. The fonts in `app/static/fonts` are under the SIL Open Font License.
