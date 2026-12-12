# StockLens News Admin (offline page): change log

## 1.1.0, development (12 December 2026), branch `feat/news-admin-github-publisher`

**Not a delivered release.** `StockLensNewsAdmin-Final.html` stays the audited 1.0.1 page. This version is built as
`StockLensNewsAdmin.html`.

**Added:**
- **Publishing tab**, replacing "Publishing preview":
  - creates an ECDSA P-256 publishing key, kept wrapped inside the vault and unwrapped non-extractable and sign-only while
    the vault is open;
  - **Export for publishing** downloads a signed, canonical snapshot with a sequence number that only goes up;
  - **Download the public key** gives `news_trust.json`.
- `NA.publication` (canonical JSON, strict envelope checks, signature check, diff, duplicates, age) and `NA.signing` in
  `core.js`.

**Changed:**
- The vault's data key is imported with `wrapKey` and `unwrapKey` as well, to wrap the signing key. Vault files from 1.0.x
  still open.
- A vault holding a damaged signing-key record is refused.

**Unchanged:** the CSP (`connect-src 'none'`), the vault format, the KDF policy, import, review and approval rules.

## Final stage (12 December 2026), branch `feat/news-admin-final`

**Delivered page:** `StockLensNewsAdmin-Final.html`, page version 1.0.1. It is byte-for-byte identical to the audited 1.0.1
build (SHA-256 `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b`).

**No application code was changed in this stage.** Every feature in the final brief was reviewed and exercised in a real
browser, and no defect or security concern was found that needed a change. Keeping the audited bytes avoids re-introducing risk.

**Added:**
- `tests/news_admin_web_load.js`: the Node.js suites can now run against the code inside a built page (`NA_HTML=<file>`), so
  the delivered file itself is tested, not only the sources.
- `test_news_admin_web.py`: runs both Node suites against `StockLensNewsAdmin-Final.html`, and checks that the Final file equals
  the build and that the 1.0.1 backup is unchanged.
- `dev/browser_check.py`:
  - a `--page` option, so it can test the delivered file;
  - 26 more steps covering the remaining features: password-strength refusals, manual entry of all four kinds, directory-missing
    behaviour, discarding an import, company identification by candidate pick, original-headline review, duplicate flag and
    navigation, reject with reason, restore, unapprove, editing an approved item, the stream filter, activity history, no
    publish control, and no browser storage of any kind.
- Kept: `backup/StockLensNewsAdmin-1.0.1.html` (untouched), and the 1.0.1 audit report and browser report under `reports/1.0.1/`.
- New documents: user guide updates (decisions, activity, Edge password prompt), `TEST_REPORT.md` and this change log.

**Removed or disabled under the feature-removal rule:** none. No feature was found to create a security concern that existing
controls do not already handle.

## 1.0.1 (12 December 2026), branch `feat/news-admin-hardening`, commit `ba83355`

**Hardening:**
- **Vault opening:**
  - decompression is capped at 64 MB, with streaming cancellation;
  - the PBKDF2 policy is exact (SHA-256, 600,000 to 2,000,000 integer rounds) and checked before key derivation;
  - fields must be exactly the expected set, with canonical base64 and fixed lengths: salt 16, IVs 12, wrapped key 48, and
    ciphertext bounds.
- **Saving:** a state too large to reopen is refused.
- **Feed import:**
  - parsing runs in linear time: crafted 5 MB files that took up to 71 s now take under 0.25 s;
  - imported links are limited to https on nseindia/bseindia, with no credentials or ports;
  - double-escaped markup is neutralised;
  - raw-text elements are handled as a browser does.

**Tests and documents:** `tests/test_news_admin_web_security.js` (18 tests), a 33-step browser check,
`SECURITY_AUDIT.md` and `EDGE_NETWORK_TEST.md`.

## 1.0.0 (12 December 2026), branch `feat/news-admin`, commit `d4a570b`

- **The page:** a single offline HTML page with a strict CSP (scripts and styles allowed by hash only; no connections, images,
  frames, workers or forms).
- **Saved NSE/BSE feed import:** RSS, Atom and saved HTML pages. Everything goes to Pending, rights are Review or Blocked, with
  duplicate checks and symbol verification.
- **Rules:** the Phase 1 rules ported to JavaScript, parity-tested against Python.
- **Encryption:** an encrypted vault file (PBKDF2-SHA-256 at 600,000 rounds, AES-256-GCM) and a 15-minute idle lock.
