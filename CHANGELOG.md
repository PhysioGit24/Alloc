# Changelog

Versions follow [Semantic Versioning](https://semver.org).

## v1.0.0

The first release.

### The app

- First-time setup, then a guided monthly session that the household approves together and that locks once approved
- Accounts and funds valued daily from public prices and fund returns, with estimates always labelled
- Calculator for splitting new money between funds, goals, net worth after estimated tax, returns next to the S&P 500, exposure, retirement projection and a year-end summary
- A demo-data script for trying the app with made-up numbers

### Security

- Passkey sign-in with no passwords, one-time invites, and server-side sessions stored only as hashes that expire after 12 hours
- Read-only containers with no Linux capabilities, running as a user that isn't root
- Balances, approved months and the activity log protected from changes by the database itself
- Setup guide for a LUKS-encrypted data volume, Tailscale-only access and encrypted restic backups
- Dependencies locked by hash, GitHub Actions and the base image pinned, with `pip-audit`, CodeQL and Dependabot
- A threat model in the README and a security policy for private reports
