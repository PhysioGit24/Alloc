# Privacy fixes

Goal: no amount is ever stored next to who did it, no raw IP address is stored or
logged, and a PRIVACY.md states what the project can promise. Old audit rows stay
(the log is append-only by design).

Files: `app/auth.py`, `app/logic.py`, `app/main.py`, `Dockerfile`, `PRIVACY.md`,
`README.md`, `STATUS.md` if present, a test in `tests/test_web.py`.

## Steps

- [x] 1. `app/auth.py` `_ip()`: return a keyed hash of the client IP (HMAC-SHA256 with
  the app's secret key, short hex) instead of the IP. Rate limiting keeps working
  because the same IP gives the same hash. Test: existing auth/rate-limit tests pass;
  a new test checks a failed login's audit row has no raw IP.
- [x] 2. Drop amounts from audit details: `logic.py` `plan_saved` (`savings`) and
  `main.py` `plan_recorded` (`amount`). Keep counts and months. Test: a new test saves
  a plan and checks the audit detail has no amount.
- [x] 3. `main.py` approval push: don't name the user ("A partner approved ...").
- [x] 4. `Dockerfile`: add `--no-access-log` to uvicorn so IPs and paths aren't in container logs.
- [x] 5. `PRIVACY.md`: the promise (project runs no server, holds nothing; what price
  sources see; no amounts next to names; no IPs stored; push has no amounts or names),
  the limits (anyone with the DB file reads it; use the encrypted volume and backups in
  `deploy/SETUP.md`; audit rows from before this change keep their old details), and
  how to check. Link it from the README Privacy section.
- [ ] 6. Full test suite, review, PR, preview.
