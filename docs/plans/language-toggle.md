# Language toggle from the first screen

## Goal

Hebrew is the default from the very first screen, and an English / עברית switch on the
sign-in screens lets anyone change it before they have an account. The language picked
there becomes the new account's language. Covers both the server app and the phone
version (`web/`).

Decisions (Eshed may change):
- Hebrew is the default for everyone who hasn't picked, whatever the browser's language.
- People who already have an account keep the language saved in Settings.
- The phone version's unlock, first-start and backup screens get Hebrew too.

## Files

- `app/i18n.py`: `page_lang` before sign-in reads a `lang` cookie, else `he`; new Hebrew strings.
- `app/main.py`: `POST /language` (no sign-in needed) sets the cookie and redirects back;
  the phone's first user (`main.py:194`) gets the picked language.
- `app/auth.py:202`: a new person's language comes from `page_lang`, not Accept-Language.
- `app/templates/_lang_switch.html` (new), included by `login.html`, `register.html`, `setup.html`.
- `app/static/style.css`: switch layout (LTR and RTL).
- `web/unlock.html`, `web/unlock.js` (+ `index.html`, `update.html`): Hebrew text, `dir=rtl`,
  the same switch, choice kept in `localStorage`; passed on to the app's first user.
- `tests/test_web.py`, `tests/test_i18n.py`, `web/check.js`.

## Steps

1. [x] Server default and cookie: `page_lang` uses cookie `lang` then `he`; `POST /language`
   (validated against `i18n.LANGUAGES`, same-origin, safe `next` path only). Test: no cookie
   gives `lang="he" dir="rtl"` on /login; after posting `en`, /login is English.
2. [x] Switch on login, register and setup pages. Test: each page shows both buttons, the
   current one marked `aria-pressed="true"`.
3. [x] New account gets the picked language (register and the phone's first user).
   Test: register with cookie `en` gives a user with `language='en'`; with no cookie, `he`.
4. [x] Phone screens in Hebrew: text table in `unlock.js`, switch on the first visible card,
   `lang`/`dir` set on `<html>`, default `he`. Test: `web/check.js` or a unit test that every
   English text has a Hebrew one.
5. [x] Playwright check of login (server) and unlock (phone) in both languages, phone width.
6. [x] Update STATUS/CHANGELOG, test count; review; PR; preview. (preview still to do)
