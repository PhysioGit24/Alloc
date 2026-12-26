# Privacy

What this project does and does not do with your data. This is the technical description. The privacy policy, terms, cookies and accessibility statement are drafts in [`app/static/legal/`](app/static/legal/en.html) until the phone version has a public address.

## What it promises

- The project never receives your financial data. On a self-hosted server it is one SQLite file that only you hold; in the phone version it is one encrypted file on your phone.
- A self-hosted server doesn't use any server of ours. The phone version downloads its files from a web host and, when built with one, gets prices through a [relay](#the-phone-version). There is no public address yet; when there is, the project will run that relay.
- No analytics, telemetry or error reporting. The browser loads nothing from other sites. The public relay will be watched through its host's own totals and a test request for one fixed public price; phones send nothing for that.
- Apart from the optional RiseUp connection below and the optional phone notifications, the server only asks for public data.
- The server asks public price sources for prices. They see which funds it asks about, and the server's IP address. They never see your units or amounts. A fund's name is not sent, but whatever reads as a fund number or ticker where one is expected is, so a single short word typed there is sent too.
- The activity log records who did what, never amounts. It stores only a keyed hash of IP addresses, used to limit failed sign-in attempts.
- Container access logs are off, so addresses and paths are not written there.
- Phone notifications (optional) never contain amounts, account names or user names.

## RiseUp (optional, off until connected)

If you connect it, the server talks to `input.riseup.co.il` about your household's own data.

- **When:** only when you connect and when you tap "Suggest from RiseUp". Never on a plain page open or in the daily job.
- **What is sent:** your RiseUp code and a date (the end of the month being forecast). RiseUp also sees the server's IP address. Nothing you entered in this app is sent.
- **What comes back:** your budget and the expected balance of your bank accounts. The suggestion shows account names, expected balances and totals to both members. Nothing RiseUp answers is stored or logged. An amount you confirm is saved like one you typed.
- **What is stored:** the code (encrypted), who connected and when, and your safety cushion if you set one. The activity log records connecting, disconnecting and saving the cushion, without values.
- **The code:** choose only `balances:read` and `budget:read` when you make it. It can read, not move money, and lasts 30 days at most.
- **Removing it:** tap Disconnect under Settings, RiseUp, then revoke the code at [RiseUp](https://input.riseup.co.il/developer/tokens). Disconnect removes it from this server's database; only revoking stops copies, such as one in an older backup.

## The phone version

The app can also run inside the phone's browser, without a server. The sections above about your server and RiseUp don't apply to it.

- **Where the data is:** one encrypted file in the browser's private storage on that phone.
- **Encryption:** AES-256-GCM, with a random key made on the phone. That key is stored wrapped by a key made from your passphrase (PBKDF2-SHA-256, 600,000 rounds) and, if you turn it on and the phone supports it, by your passkey (Face ID or fingerprint).
- **Losing it:** there are no recovery words. If the phone is lost, its browser data is cleared, or you forget the passphrase and have no working passkey, the data is gone unless you have a backup file.
- **Backups:** a backup is the encrypted database and the passphrase-wrapped key, so it opens with your passphrase on another device. Anyone who has the file can try to guess the passphrase, so choose a long one.
- **Guessing on the phone:** wrong passphrases bring a growing delay, but someone with the phone can clear that count.
- **Price relay (only if the app was built with one):** the phone encrypts its requests all the way to each price source, and the relay passes the bytes on.
  - The relay sees: the phone's network address, which price site it talks to, when, how many connections and how much data. From the amount of data someone could guess roughly how many funds you follow.
  - The relay can't see: which funds, units, amounts or names. It keeps addresses in memory to limit use and writes nothing to disk or a log. Whoever hosts it, or a proxy in front of it, may keep logs of their own.
  - The price sites see: a request for a fund number or ticker, sometimes with a date (such as a purchase date), coming from the relay's address and not the phone's. Units and amounts are never sent. Names are not either, with one exception: where a fund number or ticker is expected, a single short word typed there (up to 12 Latin letters and digits, or one with a digit, `.`, `=`, `&` or `^`) reads as a ticker and is sent.
- **The address serving it:** it sees the requests for the app's files, so your IP address and when. Your data is not sent to it. It does decide what code runs, though, so only use an address you trust: changed code could read your data once you unlock it.

## Limits

- Anyone who can read the database file, or an unencrypted backup, can read every balance. Use the encrypted volume and encrypted backups described in `deploy/SETUP.md`.
- The app does not encrypt the files you download from Settings or the daily copies it keeps next to the database. Anyone who has one can read your data.
- The RiseUp code is encrypted with a key made from the app's secret key. That protects a copied database or backup, as long as the key wasn't copied with it (by default the key is a file next to the database). It doesn't protect a server someone has taken over.
- Activity log rows written before this change keep their old details (amounts and raw IP addresses), because the log is append-only.
