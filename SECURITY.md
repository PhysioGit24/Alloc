# Security policy

## Report a vulnerability

Please report it privately: [open a private report](https://github.com/PhysioGit24/family-finance/security/advisories/new), or use **Report a vulnerability** on the repository's **Security** tab. Only the maintainer sees it. Please don't open a public issue or pull request for it.

It helps to include:

- what an attacker could do, and what they need to have first
- the steps to reproduce it, ideally on a new installation with made-up data
- the version or commit, and any settings you changed

Never include real balances, account names, passkeys or a copy of your database.

## Supported versions

Only the newest version gets security fixes: the `main` branch and the `latest` container image. To update, run `docker compose pull && docker compose up -d`.

## Scope

**In scope**

- The app in `app/`: sign-in, invites, sessions, access without signing in, cross-site attacks, and changing history that should be locked
- The container setup: `Dockerfile` and the Compose files
- The scripts and example rules in `deploy/`
- The workflows in `.github/` and the published container image

**Out of scope**

- Attacks that need root or Docker access to the server, or an unlocked device that's already signed in
- One household member seeing the other's data, because both see everything by design
- Vulnerabilities in Tailscale, restic, Docker, browsers or passkey providers. Report those to their own projects. A mistake in how this project uses them is in scope.
- The price and fund-return websites the app reads from, and RiseUp's own service (`input.riseup.co.il`). How this app handles your RiseUp code is in scope.

Please test only on your own installation.
