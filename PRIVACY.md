# Privacy

What this project does and does not do with your data.

## What it promises

- The project runs no server and never receives your data. Your data is one SQLite file on your own server.
- No analytics, telemetry or error reporting. The browser loads nothing from other sites.
- Apart from the optional RiseUp connection below and the optional phone notifications, the server only asks for public data.
- The server asks public price sources for prices. They see which funds it asks about, and the server's IP address. They never see your units, amounts or names.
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

## Limits

- Anyone who can read the database file, or an unencrypted backup, can read every balance. Use the encrypted volume and encrypted backups described in `deploy/SETUP.md`.
- The RiseUp code is encrypted with a key made from the app's secret key. That protects a copied database or backup, as long as the key wasn't copied with it (by default the key is a file next to the database). It doesn't protect a server someone has taken over.
- Activity log rows written before this change keep their old details (amounts and raw IP addresses), because the log is append-only.
