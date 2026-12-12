# StockLens News Admin: final test report

- **Date:** 12 December 2026
- **Tested file:** `StockLensNewsAdmin-Final.html`, SHA-256 `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b` (page version 1.0.1)
- **Branch:** `feat/news-admin-final`
- **Where:** Linux, Node.js v22, Python 3.13, headless Google Chrome (Chromium engine)

Every result below comes from a test that was actually run on the delivered file, or on its sources where stated.

## Summary

| Suite | Run against | Result |
|---|---|---|
| Full Python suite (`python -m unittest discover`): Phase 1, Phase 2, the offline page runner and parity tests, and all other StockLens tests | sources and the Final file | 2248 run, OK (skipped=1) |
| All JavaScript files in `tests/` | sources | 36 of 36 pass |
| `tests/test_news_admin_web.js`: import, vault, CSP and built-page checks | **Final HTML** | 23 / 23 pass, 0 fail |
| `tests/test_news_admin_web_security.js`: KDF policy, lengths, decompression bombs, tampering, wrong passwords, password change and recovery, XSS, XML attacks, parser time limits | **Final HTML** | 18 / 18 pass, 0 fail |
| `dev/browser_check.py`: the Final file opened from `file://` | **Final HTML** | 59 / 59 steps pass |
| **Windows Microsoft Edge network test** (`EDGE_NETWORK_TEST.md`) | Windows computer | **NOT RUN.** It must be run by the owner on the Windows computer |

## Coverage against the brief's test list

| Required test | Where | Result |
|---|---|---|
| Existing Python test suite | full suite | pass |
| All JavaScript test suites | `tests/*.js` | pass |
| Security-specific Node tests | `test_news_admin_web_security.js` on the Final file | pass |
| Vault encryption and recovery | Node vault tests; browser: save, reopen, password change, recovery from an older file | pass |
| Malicious XML and HTML imports | Node: DOCTYPE/ENTITY, XXE, billion laughs, XInclude, stylesheet, unclosed raw-text elements; browser: hostile files | pass |
| XSS | Node: 17 payloads × escaped, CDATA, saved HTML, BSE blocks and BSE RSS; browser: DOM audit after import and on the item page | pass |
| Decompression bomb | Node: 100 MB → under 200 KB bomb refused, streaming limit; browser: bomb vault refused | pass |
| Password strength and KDF validation | Node: weak and mismatched passwords, KDF policy; browser: weak, low-variety and mismatched passwords refused | pass |
| Duplicate and symbol verification | Node and Python parity tests; browser: duplicate flag and navigation, unknown symbol blocks approval, candidate pick verifies | pass |
| CSP verification | Node: CSP of the Final file (hashes, no unsafe or host sources); browser: CSP blocks seen | pass |
| Offline network tests | browser: zero http(s) requests over the whole run; fetch, image and WebSocket from inside the page blocked | pass (Chrome on Linux). **Edge on Windows: not run** |
| Browser functionality | 59 browser steps | pass |

## Browser steps (Final file)

| # | Step | Result |
|---|---|---|
| 1 | version shown | PASS |
| 2 | weak password refused (length) | PASS |
| 3 | weak password refused (variety) | PASS |
| 4 | mismatched passwords refused | PASS |
| 5 | create vault | PASS |
| 6 | import 4 samples (14 pending) | PASS |
| 7 | approve refused without the rights tick | PASS |
| 8 | preview has exactly the public fields | PASS |
| 9 | fetch from inside the page is blocked | PASS |
| 10 | image load is blocked | PASS |
| 11 | WebSocket is blocked | PASS |
| 12 | saved vault holds no plain text | PASS |
| 13 | save clears the unsaved badge | PASS |
| 14 | lock hides all data | PASS |
| 15 | unlock with a wrong password is refused | PASS |
| 16 | unlock restores the work | PASS |
| 17 | no lock before 15 minutes | PASS |
| 18 | idle lock after 15 minutes | PASS |
| 19 | password change refuses a wrong current password | PASS |
| 20 | password fields are cleared | PASS |
| 21 | new file refuses the old password | PASS |
| 22 | new file opens with the new password | PASS |
| 23 | recovery: the older file still opens with the old password | PASS |
| 24 | hostile vault refused: tampered.slnvault | PASS |
| 25 | hostile vault refused: bomb.slnvault | PASS |
| 26 | hostile vault refused: weak-kdf.slnvault | PASS |
| 27 | hostile vault refused: short-salt.slnvault | PASS |
| 28 | XSS preview inert: xss_feed.xml | PASS |
| 29 | XSS item page inert: xss_feed.xml | PASS |
| 30 | XSS item cannot be approved: xss_feed.xml | PASS |
| 31 | XSS preview inert: xss_page.html | PASS |
| 32 | XSS item page inert: xss_page.html | PASS |
| 33 | XSS item cannot be approved: xss_page.html | PASS |
| 34 | without the directory, symbols are not verified | PASS |
| 35 | discard import adds nothing | PASS |
| 36 | manual entry: official press release | PASS |
| 37 | PIB item is Clear and approvable without the tick | PASS |
| 38 | approve a Clear item | PASS |
| 39 | manual entry: media news (market-wide) | PASS |
| 40 | manual entry: company press release (Clear on own site) | PASS |
| 41 | manual entry: an unknown NSE symbol blocks approval | PASS |
| 42 | company identification offers candidates | PASS |
| 43 | original (source) headline is shown for review | PASS |
| 44 | picking a candidate verifies the symbol | PASS |
| 45 | duplicate is flagged on the item | PASS |
| 46 | duplicate link opens the other item | PASS |
| 47 | reject needs a reason | PASS |
| 48 | reject with a reason | PASS |
| 49 | restore a rejected item | PASS |
| 50 | move an approved item back to pending | PASS |
| 51 | editing an approved item returns it to pending | PASS |
| 52 | stream filter shows only that section | PASS |
| 53 | activity history records each decision | PASS |
| 54 | activity history holds no private text | PASS |
| 55 | no publish control anywhere | PASS |
| 56 | no localStorage, sessionStorage, cookies, IndexedDB or caches | PASS |
| 57 | no network requests | PASS |
| 58 | no unexpected console errors | PASS |
| 59 | no dialogs | PASS |

Requests seen during the browser run: only `file://` page loads (8); no `http://` or `https://` request.
CSP blocks recorded (the deliberate test requests): 3.

## Node tests on the Final file

### test_news_admin_web.js

| Test | Result |
|---|---|
| NSE RSS sample: 6 records, fields extracted, all pending, rights review or blocked, duplicate flagged | PASS |
| NSE saved page: the announcements table is read; scripts, iframes and images in the page are ignored | PASS |
| BSE RSS sample: titles split into company, scrip code and subject; GMT and +0530 dates converted to IST; http links upgraded | PASS |
| BSE saved page: announcement blocks with disseminated time and PDF link | PASS |
| re-importing the same file adds nothing; the same filing from both exchanges is flagged as a duplicate once the symbol is picked | PASS |
| the exchange chosen must match the file; a file that names no exchange is accepted with a warning | PASS |
| Atom feeds are read | PASS |
| long descriptions are cut to 1,000 characters; subjects to 200; the full filing is never stored | PASS |
| refused: DOCTYPE / ENTITY (XXE, billion laughs), binary, ZIP/Office, empty, oversized, too many records, unknown formats | PASS |
| refused: text that is neither UTF-8 nor Windows-1252 | PASS |
| markup and script in feed text become plain text; javascript:, data: and http(s) non-exchange http links are dropped | PASS |
| symbols that do not have NSE symbol shape are ignored, never trusted | PASS |
| an unreadable or future date is a problem on the item, not a crash | PASS |
| the parser never uses DOM parsing, innerHTML, eval or network APIs | PASS |
| imported items never approve or publish themselves; Review items need the rights tick; edits return approved items to pending | PASS |
| the publishing preview holds public fields only | PASS |
| vault: round trip, wrong password, tampering, wrong format, no plain text in the file | PASS |
| vault: fresh nonce each save; password change; weak passwords refused | PASS |
| vault: a state with a malformed item or directory is refused on open | PASS |
| built page is up to date with its sources | PASS |
| built page: strict CSP allowing only its own inline script and style (by hash), no connections | PASS |
| built page: no external resources, no inline handlers, no HTML injection sinks, no network or storage APIs | PASS |
| samples are marked synthetic | PASS |

### test_news_admin_web_security.js

| Test | Result |
|---|---|
| KDF policy: fewer than 600,000 PBKDF2 rounds, non-integers, strings, huge counts, other hashes or KDFs are refused before key derivation | PASS |
| KDF policy: the allowed range opens only when the AAD-bound value is genuine (600,001 is refused as tampered) | PASS |
| malformed vaults: wrong format/version, missing or extra fields, wrong types, bad dates are refused before key derivation | PASS |
| field lengths: salt 16, IVs 12, wrapped key 48 bytes, ciphertext within bounds; checked before key derivation | PASS |
| strict base64: whitespace, URL-safe characters, missing padding and junk are refused | PASS |
| tampering: one flipped bit in any field, or any header change, is refused; the error never says which | PASS |
| wrong passwords: empty, near-miss, other case, over-long, non-string | PASS |
| decompression bomb: a 100 MB payload compressed to ~100 KB is refused without inflating it all | PASS |
| decompression limit is applied while streaming (direct check with a small limit) | PASS |
| payloads that are not gzip, truncated gzip, gzip with trailing junk, invalid UTF-8 or JSON, or not a News Admin state are refused | PASS |
| saving refuses a state that could not be opened again (over the size limit) | PASS |
| password change: new file opens only with the new password; older files still open with the old one (recovery) | PASS |
| XSS payloads in an NSE RSS file (escaped and CDATA): text only, links dropped, nothing approvable | PASS |
| XSS payloads in a saved NSE HTML page: scripts and handlers dropped, cells read as text, links dropped | PASS |
| XSS payloads in BSE blocks and BSE RSS | PASS |
| an unclosed script or iframe hides the rest of a saved page (read as a browser would); the import then finds nothing | PASS |
| XML attacks: external entities, parameter entities, billion laughs, DOCTYPE after comments, xml-stylesheet, XInclude | PASS |
| crafted 5 MB files are parsed or refused quickly (linear-time scanning) | PASS |

## Not tested

- **Windows Microsoft Edge on the Windows computer.** Not possible here; required before security clearance.
- **Real NSE/BSE saved files.** Only synthetic samples in the observed structure were used. A real file that doesn't match is
  refused with a reason; the parser is never loosened.
