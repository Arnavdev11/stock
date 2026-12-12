# Security audit: StockLens News Admin offline page, version 1.0.1 (Phase 2 hardening)

- **Date:** 12 December 2026
- **Scope:** `news_admin_web/StockLensNewsAdmin.html`, built from `news_admin_web/src/`
- **Branch:** `feat/news-admin-hardening`
- **Baseline:** version 1.0.0, kept unchanged as `news_admin_web/backup/StockLensNewsAdmin-1.0.0.html`
  (SHA-256 `0dc5f6ec56beea3a2d847025072501933830d7bd116b628e71b8bf8c4d9b9930`)
- **Unchanged:** the workflow, interface, categories and publishing rules. The only visible change is the version label in
  the header (1.0.0 → 1.0.1).

## Clearance status: NOT CLEARED

Required test 6, the offline network test in **Windows Microsoft Edge**, has not been run. It can't be run from the
development environment: there is no Windows machine, and Edge can't be downloaded there. Every other required test passes.
The page must not be used with real data until you run `EDGE_NETWORK_TEST.md` on your Windows computer and all four parts pass.

## Findings and fixes

| # | Finding in 1.0.0 | Severity | Fix in 1.0.1 | Test |
|---|---|---|---|---|
| 1 | Unbounded gzip decompression when opening a vault: a small file could inflate to gigabytes | High (crash / denial of service) | Streaming decompression, stopped and cancelled as soon as output passes 64 MB. The gzip header is checked first. Saving refuses a state over 64 MB, so no unopenable vault is ever written | A 100 MB bomb compressed to under 200 KB is refused with "larger than 64 MB"; memory growth is checked; the streaming limit is also checked directly with a 1 MB limit |
| 2 | PBKDF2 rounds accepted from 100,000 to 10,000,000, so a weakened or very slow vault could be opened | Medium | Exact policy: PBKDF2, SHA-256, an integer number of rounds from 600,000 to 2,000,000. New vaults always use 600,000. Checked before any key derivation | Values 1, 1,000, 100,000, 599,999, 600,000.5, "600000", null, negative, 2,000,001, 10⁹ and ∞, plus SHA-1, SHA-512, scrypt and wrong case: all refused within 120 ms (no key derivation started) |
| 3 | No length or structure checks before the cryptography | Medium | Exact field sets (no missing or extra fields) and a valid `created_at` date. Strict, canonical base64. Byte lengths: salt 16, both IVs 12, wrapped key 48, ciphertext from 34 bytes up to the file limit. The unwrapped key must be 32 bytes. Text must be valid UTF-8 | Wrong lengths for every field, non-canonical base64 (whitespace, URL-safe characters, missing padding), wrong types, extra or missing fields, other format or version: all refused before key derivation |
| 4 | **New:** the feed parser could be made to run for over a minute by a crafted 5 MB file. Measured: 71 s for repeated unclosed `<item`, 19 s for repeated `<` | High (tab freezes) | All scanning rewritten to run in one pass (forward `indexOf` scanning; no pattern can cross `<` or `>`) | 11 crafted 5 MB files: each finishes in under 3 s (measured under 0.25 s). The worst case was 71 s before the fix |
| 5 | **New:** links in imported records could carry credentials or point to any https host | Medium (phishing link reaching review) | Imported links are kept only if they use https on nseindia.com, nseindia.in or bseindia.com (including subdomains), with no user name, password or port. All others are dropped with a warning | 13 hostile links: `javascript:`, mixed case, a split `java` + `script:`, `data:`, `vbscript:`, `http:`, a look-alike host, a custom port, `user:pw@`, `//`, `file:` and quote injection. All dropped |
| 6 | **New:** double-escaped markup in BSE page text (`&#x3C;img …&#x3E;`) became literal markup text after decoding | Low (always shown as text; approval blocked by the headline check) | Text is decoded twice, tags are removed after each decoding, and any remaining `<` that could start markup is replaced with `‹`. The same path is used for every field | No `<letter` sequence survives any XSS corpus import; markup-like headlines still block approval |
| 7 | **New:** an unclosed `<svg>`, `<math>` or `<object>` hid the rest of a saved page; an unclosed `<script>`, `<iframe>`, `<style>` or `<textarea>` correctly did | Low (refused import, no exposure) | Raw-text elements run to their closing tag or the end of the page, as in a browser. Other non-text elements drop only their own tag when unclosed | An unclosed script, iframe, textarea or style hides the rest; an unclosed svg loses only its own tag |

## Tests run (all passed)

| Suite | Result |
|---|---|
| `tests/test_news_admin_web_security.js`: new hardening tests | 18 / 18 |
| `tests/test_news_admin_web.js`: import, vault and built-page checks from version 1.0.0 | 23 / 23 |
| `test_news_admin_web.py`: runs both Node suites, JavaScript/Python rule parity on 99 cases, backup intact, build up to date | 14 / 14 |
| Full Python suite, including Phase 1 and Phase 2 | 2,245 run, 0 failed, 1 skipped (the same test is skipped on `main`) |
| All 35 JavaScript files in `tests/` | all exit 0 |
| `dev/browser_check.py`: headless Chrome on Linux, page opened from `file://` | 33 / 33 steps, three consecutive runs |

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
| `StockLensNewsAdmin.html` (1.0.1) | in the delivery note (this report is part of the build, so it can't contain its own build's hash) |
| `backup/StockLensNewsAdmin-1.0.0.html` (untouched) | `0dc5f6ec56beea3a2d847025072501933830d7bd116b628e71b8bf8c4d9b9930` |
