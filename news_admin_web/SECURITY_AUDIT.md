# Security audit: StockLens News Admin offline page, final (page version 1.0.1)

- **Date:** 12 December 2026
- **Scope:** `StockLensNewsAdmin-Final.html`, SHA-256 `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b`. It is
  identical to the 1.0.1 build of `news_admin_web/src/`.
- **Branch:** `feat/news-admin-final`, from `feat/news-admin-hardening` at `ba83355`
- **Baseline:** version 1.0.0, kept unchanged as `news_admin_web/backup/StockLensNewsAdmin-1.0.0.html`
  (SHA-256 `0dc5f6ec56beea3a2d847025072501933830d7bd116b628e71b8bf8c4d9b9930`)
- **Unchanged:** the workflow, interface, categories and publishing rules. The only visible change is the version label in
  the header (1.0.0 → 1.0.1).

## Clearance status: NOT CLEARED

All tests that can be run here passed on the delivered Final file (see `TEST_REPORT.md`). The required offline network test in
**Windows Microsoft Edge** on the owner's computer has not been run. It can't be run from the
development environment: there is no Windows machine, and Edge can't be downloaded there. Every other required test passes.
The page must not be used with real data until you run `EDGE_NETWORK_TEST.md` on your Windows computer and all four parts pass.

## Final-stage review (no code change)

Each requirement of the final brief was checked against the page:

| Area | Requirement | Finding |
|---|---|---|
| Architecture | Single offline HTML file; no Python, external libraries, CDN, scripts, fonts, API calls, background processes, server, port, telemetry, cloud storage or sync | Met. One file with one inline script and one inline style. Verified by test: no network APIs, no workers, no storage APIs, zero http(s) requests |
| CSP | `default-src 'none'`; no external connections, images, WebSockets, frames or objects; no eval or dynamic functions; no `unsafe-inline` or `unsafe-eval` | Met. Script and style are allowed by SHA-256 only. Verified on the Final file; fetch, image and WebSocket are blocked in the browser |
| Encryption | AES-256-GCM; PBKDF2-SHA-256 at 600,000 or more rounds; vault validation; decompression limits; idle and manual lock; tamper detection; size and field limits | Met and tested on the Final file |
| Private data | No passwords in plaintext; nothing in localStorage, sessionStorage, cookies, IndexedDB or caches; the user controls vault files | Met. Browser test: every store is empty after a full session. Passwords are never written anywhere; if Edge offers to save one, choose Never |
| News features 1–17 | Pending, approved and rejected lists; manual entry; feed import; duplicates; symbol verification; company identification; date and time; source link; headline editing; original headline and summary review; rights status; manual rights approval; preview; activity history; vault backup and recovery | All present and exercised in the browser |
| Categories | The 14 categories unchanged | Unchanged; rule parity with Python tested |
| Feed import | Manual saved files only; RSS, Atom and saved HTML; no fetching, scraping or undocumented APIs | Met; no network code exists |
| Publishing | Switched off; no website connection, credentials or keys | Met; no publish, send, upload or export control exists |

Feature-removal rule: no feature was found to create a security concern that existing controls do not already handle, so none
was removed or disabled.

## Findings and fixes in 1.0.1 (kept)

| # | Finding in 1.0.0 | Severity | Fix in 1.0.1 | Test |
|---|---|---|---|---|
| 1 | Unbounded gzip decompression when opening a vault: a small file could inflate to gigabytes | High (crash / denial of service) | Streaming decompression, stopped and cancelled as soon as output passes 64 MB. The gzip header is checked first. Saving refuses a state over 64 MB, so no unopenable vault is ever written | A 100 MB bomb compressed to under 200 KB is refused with "larger than 64 MB"; memory growth is checked; the streaming limit is also checked directly with a 1 MB limit |
| 2 | PBKDF2 rounds accepted from 100,000 to 10,000,000, so a weakened or very slow vault could be opened | Medium | Exact policy: PBKDF2, SHA-256, an integer number of rounds from 600,000 to 2,000,000. New vaults always use 600,000. Checked before any key derivation | Values 1, 1,000, 100,000, 599,999, 600,000.5, "600000", null, negative, 2,000,001, 10⁹ and ∞, plus SHA-1, SHA-512, scrypt and wrong case: all refused within 120 ms (no key derivation started) |
| 3 | No length or structure checks before the cryptography | Medium | Exact field sets (no missing or extra fields) and a valid `created_at` date. Strict, canonical base64. Byte lengths: salt 16, both IVs 12, wrapped key 48, ciphertext from 34 bytes up to the file limit. The unwrapped key must be 32 bytes. Text must be valid UTF-8 | Wrong lengths for every field, non-canonical base64 (whitespace, URL-safe characters, missing padding), wrong types, extra or missing fields, other format or version: all refused before key derivation |
| 4 | **New:** the feed parser could be made to run for over a minute by a crafted 5 MB file. Measured: 71 s for repeated unclosed `<item`, 19 s for repeated `<` | High (tab freezes) | All scanning rewritten to run in one pass (forward `indexOf` scanning; no pattern can cross `<` or `>`) | 11 crafted 5 MB files: each finishes in under 3 s (measured under 0.25 s). The worst case was 71 s before the fix |
| 5 | **New:** links in imported records could carry credentials or point to any https host | Medium (phishing link reaching review) | Imported links are kept only if they use https on nseindia.com, nseindia.in or bseindia.com (including subdomains), with no user name, password or port. All others are dropped with a warning | 13 hostile links: `javascript:`, mixed case, a split `java` + `script:`, `data:`, `vbscript:`, `http:`, a look-alike host, a custom port, `user:pw@`, `//`, `file:` and quote injection. All dropped |
| 6 | **New:** double-escaped markup in BSE page text (`&#x3C;img …&#x3E;`) became literal markup text after decoding | Low (always shown as text; approval blocked by the headline check) | Text is decoded twice, tags are removed after each decoding, and any remaining `<` that could start markup is replaced with `‹`. The same path is used for every field | No `<letter` sequence survives any XSS corpus import; markup-like headlines still block approval |
| 7 | **New:** an unclosed `<svg>`, `<math>` or `<object>` hid the rest of a saved page; an unclosed `<script>`, `<iframe>`, `<style>` or `<textarea>` correctly did | Low (refused import, no exposure) | Raw-text elements run to their closing tag or the end of the page, as in a browser. Other non-text elements drop only their own tag when unclosed | An unclosed script, iframe, textarea or style hides the rest; an unclosed svg loses only its own tag |

## Tests run on the Final file (all passed; details in `TEST_REPORT.md`)

| Suite | Result |
|---|---|
| `tests/test_news_admin_web_security.js`, run against the code inside `StockLensNewsAdmin-Final.html` | 18 / 18 |
| `tests/test_news_admin_web.js`, run against the code inside `StockLensNewsAdmin-Final.html` | 23 / 23 |
| `test_news_admin_web.py`: both Node suites on the sources and on the Final file; JavaScript/Python rule parity on 99 cases; Final equals the build; backups intact | 17 / 17 |
| Full Python suite, including Phase 1 and Phase 2 | 2,248 run, 0 failed, 1 skipped (the same test is skipped on `main`) |
| All 36 JavaScript files in `tests/` | all exit 0 |
| `dev/browser_check.py --page StockLensNewsAdmin-Final.html`: headless Chrome on Linux, opened from `file://` | 59 / 59 steps |
| Windows Microsoft Edge network test | **not run** |

In 1.0.1, the security part of the browser check was 33 steps and passed in three consecutive runs. In the final stage it was
extended to 59 steps (see `CHANGELOG.md`).

The browser check covers:

- **Create, import, approve:**
  - create a vault and load the directory;
  - import all four samples (14 pending);
  - Approve is refused without the rights tick, then works with it;
  - the preview holds exactly the 13 public fields.
- **Network blocking from inside the page:** a fetch, an image load and a WebSocket to outside hosts are all blocked.
- **Save:** the vault file holds no readable text, and saving clears the "Unsaved changes" badge.
- **Lock and unlock:**
  - manual lock hides all data;
  - a wrong password is refused, and the right one restores unsaved work;
  - no lock after 14 minutes; the idle lock happens at 15½ minutes, using a fast-forwarded browser clock.
- **Password change and recovery:**
  - a wrong current password is refused, and the password fields are cleared;
  - the new file refuses the old password and opens with the new one;
  - recovery: the older file still opens with the old password.
- **Hostile vaults:** tampered, decompression-bomb, weakened-KDF and short-salt vaults are all refused at the open screen.
- **XSS imports** (an RSS file and a saved page, 17 payloads, each in escaped and raw/CDATA form):
  - nothing runs: no `window.__xss`, and still exactly one script;
  - no image, frame, svg, form, base or meta element and no event-handler attribute is created in the page;
  - no link outside the page appears;
  - Approve is disabled.
- **Whole run:** no network requests at all, no unexpected console errors, no dialogs.

## Controls unchanged from 1.0.0 (still verified)

- **Content-Security-Policy** (`default-src 'none'`):
  - the one inline script and the one style block are allowed by SHA-256 hash only;
  - `connect-src`, `img-src`, `frame-src`, `object-src`, `worker-src`, `form-action` and `base-uri` are all `'none'`;
  - no `unsafe-inline`, `unsafe-eval`, hosts or wildcards.
- **No dangerous code in the page script:** no `innerHTML`, `eval` or `new Function`, no network APIs, and no storage APIs
  (browser storage, cookies, workers).
- **Imported text is never rendered as HTML:** the interface builds every element with `textContent`, and the parser never
  uses DOM parsing.
- **Encryption:** AES-256-GCM, with the header bound to the ciphertext as authenticated data and a fresh IV on every save.
  The data key is not extractable from WebCrypto.
- **Manual approval:** imported records are always Pending, rights are Review or Blocked, and the rights tick is required.
  The preview holds public fields only.

## Remaining risks

1. **Edge on Windows untested (blocks clearance).** Edge's handling of `file://` pages should match Chrome's, since both use
   the Chromium engine, but that hasn't been verified. Run `EDGE_NETWORK_TEST.md`.
2. **Real exchange files untested.** The importer was tested with synthetic samples built from the observed structure; real
   saved NSE/BSE pages may differ. An unrecognised file is refused, never guessed.
3. **PBKDF2 instead of scrypt.** WebCrypto offers no memory-hard key derivation. At 600,000 rounds, a stolen vault can still
   be attacked offline with GPUs if the passphrase is weak. Use 5–6 random words.
4. **Malware or a malicious extension on the computer** can read the page while it is unlocked, or record keystrokes. The page
   can't defend against this. Use a separate Windows account or an InPrivate window, and keep Windows and Edge updated.
5. **The page file itself.** A tampered copy could remove the CSP. Check the SHA-256 before each new copy is used, and keep it
   in a folder only you can write to.
6. **Save is a download.** If the newest `.slnvault` isn't kept, work is lost; closing the tab discards unsaved work. Recovery
   means opening an older vault file, which uses the password that was in force when it was saved.
7. **Decrypted data in browser memory** while unlocked. JavaScript can't wipe strings; the 15-minute idle lock and closing the
   tab limit the exposure.
8. **Forgotten password = lost data.** There is no recovery by design.
9. **Denial of service by your own files.** Vaults are capped at 50 MB as files and 64 MB decompressed; feed files at 5 MB
   and 500 records. Extreme but valid inputs are refused rather than processed.

## SHA-256 checksums

| File | SHA-256 |
|---|---|
| `StockLensNewsAdmin-Final.html` (1.0.1) | `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b` |
| `backup/StockLensNewsAdmin-1.0.1.html` (untouched) | `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b` |
| `backup/StockLensNewsAdmin-1.0.0.html` (untouched) | `0dc5f6ec56beea3a2d847025072501933830d7bd116b628e71b8bf8c4d9b9930` |

Checksums of every deliverable are in `SHA256SUMS.txt`.
