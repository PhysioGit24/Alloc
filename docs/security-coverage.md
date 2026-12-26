# Who covers what

For each security check: what a service or the browser already does, what Alloc's own code does, and
what is left. The checks themselves are in [plans/deployment.md](plans/deployment.md). To report a
problem, see [SECURITY.md](../SECURITY.md).

**Checked 2026-12-26.** Cloudflare and Fly.io are chosen but not set up, so their rows are what to expect,
to be confirmed in review 1. **Full** means nothing is left for us except checking the setting.

Two setups:

- **Public:** the phone version's files on Cloudflare and the relay on Fly.io.
- **Self-hosted:** the server in Docker on a household's own machine, usually behind Tailscale.

## Public phone version

| Check | Already covered by | How much | Left for us |
|---|---|---|---|
| Sign-in and passwords | No accounts exist | Not needed | Nothing |
| Unlocking | Browser and phone: passkeys, Face ID, fingerprint | Partly | Passphrase rules, waiting after wrong tries, locking after 15 minutes (`web/unlock.js`, `web/router.js`) |
| Encryption on the phone | Browser: AES-GCM, PBKDF2, random numbers | Partly | Using them correctly, storing the keys, the backup file (`web/keys.js`, `web/store.js`) |
| Keeping other sites away from the data | Browser: storage belongs to one address | Full | Never change the address; serve nothing else from it |
| HTTPS certificates | Cloudflare and Fly.io, renewed for us | Full | Turn on HTTPS only; send Strict-Transport-Security |
| Floods of traffic | Cloudflare for the files. Fly.io for its network | Files: full. Relay: partly | Relay limits for each visitor and in all (`relay/server.mjs`), a spending alert |
| Security headers | Cloudflare sends what we write in a file | Partly | Write the file and test it. The pages' own CSP can't stop framing |
| Reading price traffic | TLS from the phone to the price site | Full | Keep certificate checks on (`web/check-net.mjs` tests it) |
| Relay used as an open proxy | Nobody | None | Host list, port 443, origin check, limits |
| Visitor's real address at the relay | Fly.io adds `Fly-Client-IP` | Partly | Prove a visitor can't forge it |
| CSRF and CORS | No server to attack; browser keeps sites apart | Full | Send no CORS headers |
| XSS | Browser enforces the CSP | Partly | Escaping in templates, and no code from price answers or files |
| Database access and SQL injection | Browser keeps the file private | Partly | Parameters in every query |
| Backups | Nobody. Cloudflare holds no user data | None | The backup file and its reminder. Losing the phone without one loses everything |
| Who can publish | GitHub, Cloudflare and Fly.io accounts with two-step sign-in | Partly | Protected `main`, narrow tokens, an approval for each release |
| Logs | Cloudflare and Fly.io keep their own | Partly | Turn off what isn't needed; say what remains in the privacy policy |

## Self-hosted server

| Check | Already covered by | How much | Left for us |
|---|---|---|---|
| Sign-in | Passkeys in the phone or computer; the `webauthn` package | Partly | Challenges, invites, recovery (`app/auth.py`) |
| Passwords | None exist | Not needed | Rules are in the review, in case they return |
| Sessions | Browser enforces the cookie rules | Partly | Random tokens stored as hashes, 12-hour limit, sign-out (`app/auth.py`) |
| Access to pages | Tailscale limits who reaches the server at all | Partly | Every page checks the session. SQLite has no per-row rules |
| Rate limits | Nobody | None | 10 failures for one address, 30 in all, in 15 minutes |
| CSRF | Browser: SameSite=Strict | Partly | Origin check on every change (`app/main.py`) |
| CORS and DNS rebinding | Browser blocks other sites by default | Partly | No CORS headers; unknown hosts refused |
| HTTPS | Tailscale, or the household's own proxy | Partly | The household must set it up; passkeys don't work without it |
| Security headers | Nobody | None | All sent by `app/main.py` |
| SQL injection, input, XSS | Jinja escapes text; FastAPI checks types; browser enforces the CSP | Partly | Parameters, number and file limits, careful use of `Markup` |
| Locked history | SQLite triggers | Partly | Defined in `app/db.py`. Someone with the file can still change it |
| Isolation | Docker, as set in `docker-compose.yml`: read-only, no privileges, not root | Partly | Keep those lines when overriding the file |
| Stolen disk | LUKS and TPM, if the setup guide was followed | Partly | The quick start has none of this. The restic password sits outside the volume |
| Backups | restic encrypts, checks and prunes | Partly | The household runs it, stores the password elsewhere, and tests a restore |
| Secrets | Docker can mount a key file | Partly | By default the key sits next to the database, so a copied folder has both |

## The project itself

| Check | Already covered by | How much | Left for us |
|---|---|---|---|
| Secrets in git | GitHub scanning and push protection: known key formats only | Partly | A full-history scan. A random key or a home address isn't recognised |
| Known holes in packages | Dependabot pull requests; `pip-audit` in the checks | Partly | Merge them on time; run `npm audit` for `relay/` and `web/` |
| Mistakes in code | CodeQL | Partly | The reviews |
| Tampered downloads | Pinned versions and checksums (`requirements.txt`, `web/build.py`, action commits) | Full | Read what changed before raising a version |
| Published image | GitHub's registry and its short-lived token | Partly | Who can merge to `main` decides what is published |

## What nobody covers

- Changed app files could read data once it is unlocked. Whoever controls the GitHub, Cloudflare or domain
  account controls those files, so those accounts are the most important thing to protect.
- A phone or server that someone else already controls.
- A weak passphrase on a stolen backup file.

## Check again when something changes

| Change | Check |
|---|---|
| Another host for the files | Headers, file size, commercial use, logs, certificate, who can publish. **Same address** |
| Another host for the relay | Proxy terms, which header holds the visitor's address and if it can be forged, logs, memory, whether price sites answer, country |
| A proxy in front of the relay | `RELAY_IP_HEADER`: without it, everyone shares one visitor's limits |
| A higher or lower plan | Limits, log retention, traffic protection, spending alert |
| Another way to reach a self-hosted server | HTTPS, who can reach it, `FD_ORIGIN` and `FD_RP_ID`. A changed address stops existing passkeys |
| Another backup service | Encryption before upload, retention, a test restore |
| A new price site | Terms, `relay/hosts.mjs`, `app/sources.py`, PRIVACY.md and the legal pages |
| Accounts, sync or payments | All of it: people's data would leave the phone for the first time |
| A new version of a host's terms | The hosting table in the plan. Cloudflare's changes on 2027-01-15 |
