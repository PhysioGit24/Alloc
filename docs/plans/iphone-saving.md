# Saving on an iPhone

**Goal:** the phone version saves, unlocks, backs up and restores in Safari's engine (WebKit), with the same protection against a save that is cut off.

**Cause:** `web/store.js` renames with `handle.move(name)`. WebKit only has `move(folder, name)` and throws "Not enough arguments", so the very first save fails.

## What was found

| Question | Answer | Where |
| --- | --- | --- |
| Which form does WebKit take? | Only `move(folder, name)`, both required | `FileSystemHandle.idl`; run in WebKit 27.2 |
| Does it replace an existing file? | iOS 17.0 and later: yes, in one `rename()`. iOS 16.3 to 16.7: no, it refuses | `FileSystemStorageHandle::move` at each `releases/Apple/Safari-*-iOS-*` tag; changed by WebKit 4b8a131497 |
| Chrome and Firefox? | Take the same form and replace the file | run in Chromium 160 and Firefox 162 |
| `createSyncAccessHandle` in the worker? | Works, with `truncate`, `write`, `flush` and `close` all synchronous | run in WebKit 27.2; `FileSystemSyncAccessHandle.idl` at 16.4 |
| Anything else on the save, unlock, restore or backup path? | Yes: "Download backup" said "Backup started" and gave no file, in WebKit and in Firefox. The link was clicked inside the unlock frame, where the app page's security policy blocks it. The app's own downloads start from the page itself and work | run in all three engines |
| Python in the browser? | Pyodide 314.0.8 is tested from Safari 16.4. The next version needs 17.4 | Pyodide docs at that tag and on main |

## Decision

The minimum becomes **iOS 17.0 / Safari 17.0** (was 16.4). Nothing is lost: no iPhone could save before. The page that asks for a newer browser is already there, so only its number changes.

Not done: a second way of saving for iOS 16. It would have to delete the good file before the new one is in place, or keep two copies and choose between them, and there is no iOS 16 here to test it on.

The order of a save and of a restore stays as it is, because the rename is one step on every version let in.

## Steps

- [x] 1. `web/check-webkit.mjs`: the check below. It must fail in WebKit before step 2.
- [x] 2. `web/store.js`: `move(folder, name)` in `write()` and `finishRestore()`.
- [x] 2b. `web/unlock.js`: the backup link belongs to the app page, so the security policy stays as strict as it was.
- [x] 3. `web/compat.js`, `web/update.html`, `web/words.js`: 17.0 in place of 16.4.
- [x] 4. `.github/workflows/tests.yml`: install WebKit and run the check.
- [x] 5. `CHANGELOG.md`: one phrase in the phone version's first line.
- [ ] 6. All browser checks on a fresh build, review, PR.

## The check

`web/check-webkit.mjs` runs the same flow in WebKit and in Chromium, on demo data, in a lasting profile (WebKit has no private storage in a private window):

1. Set up, save twice, reload, unlock: both saves are there. The page never says that it couldn't save.
2. Back up, restore into a new profile, and find the data. Then put the restore back to between "keys saved" and the rename: the next unlock finishes it.
3. Stop a save at each point (temp file empty, half written, complete but not renamed, renamed): the file opens as the old or the new copy, never neither, and the next save works.
4. Stop a restore at each point of its three writes and last rename: if there is a key file, the data opens with it; if there isn't, restoring again works.
5. iOS 16.7 and Safari 16.6 get the update page; iOS 17.0 doesn't.

Existing checks that must still pass: `web/check.js`, `web/check-phone.mjs`, `web/check-server.mjs`, `tests/test_i18n.py`.

## Only a real iPhone can show

Closing the app in the middle of a save, the share sheet for the backup file, Face ID, and iOS clearing storage.
