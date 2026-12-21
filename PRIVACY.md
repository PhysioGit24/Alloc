# Privacy

What this project does and does not do with your data.

## What it promises

- The project runs no server and never receives your data. Your data is one SQLite file on your own server.
- No analytics, telemetry or error reporting. The browser loads nothing from other sites.
- The server asks public price sources for prices. They see which funds it asks about, and the server's IP address. They never see your units, amounts or names.
- The activity log records who did what, never amounts. It stores only a keyed hash of IP addresses, used to limit failed sign-in attempts.
- Container access logs are off, so addresses and paths are not written there.
- Phone notifications (optional) never contain amounts, account names or user names.

## Limits

- Anyone who can read the database file, or an unencrypted backup, can read every balance. Use the encrypted volume and encrypted backups described in `deploy/SETUP.md`.
- Activity log rows written before this change keep their old details (amounts and raw IP addresses), because the log is append-only.
