# Test report: signed export and GitHub Publisher (development)

Run on 12 December 2026, on branch `feat/news-admin-github-publisher`, in the Linux development environment (Node.js 22,
Python 3.13, headless Chrome). **Every result below was actually executed.** Windows Edge and a real GitHub repository were
**not** tested; see EDGE_TEST.md.

| Suite | Result |
|---|---|
| `tests/test_news_publisher_web.js` on the sources | 21 / 21 pass |
| `tests/test_news_publisher_web.js` with `NA_HTML` = built News Admin 1.1.0 | 21 / 21 pass |
| `tests/test_news_publisher_web.js` with `NP_HTML` = built Publisher 1.0.0 | 21 / 21 pass |
| `tests/test_news_admin_web.js` / `_security.js` on the built News Admin 1.1.0 | 23 / 23, 18 / 18 pass |
| The same two suites on the delivered `StockLensNewsAdmin-Final.html` (1.0.1, unchanged) | pass |
| `test_news_publication.py` (Python website-side verifier and replay decision) | 25 / 25 pass |
| Full Python suite (`python -m unittest discover -p 'test_*.py'`) | 2,278 run, OK, 1 skipped (the same skip as on `main`) |
| All 33 `tests/test_*.js` files | pass |
| `news_publisher_web/dev/browser_check.py` (headless Chrome, fake GitHub) | 46 / 46 steps pass |
| `news_admin_web/dev/browser_check.py` on 1.1.0 and on the Final 1.0.1 | 59 / 59 each |
| `build.js --check` (both pages) | up to date |

## Update: 13 December 2026 (R1, R3 option A, R10), commit `2fec122`

All results below were run in the Linux development environment. GitHub Actions has **not** run these changes: the GitHub
CLI token available there was invalid, so no pull request or workflow run could be started. The two HTML pages are
**unchanged**, with the same SHA-256 as below, so the owner's Edge results still apply to them.

| Suite | Result |
|---|---|
| `test_news_publication.py` (R1 bootstrap and expiry, the exact recomputed digest, carry-forward, command line) | 39 / 39 pass |
| `test_news_workflows.py` (workflow structure; `news_step.sh` run end to end against a stand-in site on 127.0.0.1) | 17 pass, 1 skipped (no `news_trust.json` committed: dormant) |
| Full Python suite | 2,310 run, OK, 2 skipped (the existing skip on `main`, and the dormant-trust-file check) |
| All 33 `tests/test_*.js` files | pass |
| `build.js --check` (both pages) | up to date |

**Existing tests adjusted:**
* `test_cache_isolation.py`: the news anchor is a separate cache, outside the saved-data rules.
* `test_cache_provenance.py`: the step count goes from 30 to 35, for the five news steps.
* `test_fundamentals_cache_recovery.py`: the only explicit cache save is the news anchor's.
* `test_news_admin_web.py`: the old "no workflow mentions news" guard is narrowed to "no workflow publishes the pages;
  `index.html` has no news display".

**Manual Edge results (owner, 12 December):** see EDGE_TEST.md. E10 is application behaviour PASS and test isolation FAIL;
E11 is inconclusive.

## What the new tests cover

- **Signing key:**
  - wrapped inside the vault; non-extractable and sign-only while open (`exportKey` fails);
  - it survives seal and open, and can't be unwrapped with another vault's key;
  - a damaged or swapped record is refused, and a vault holding one does not open;
  - it is never in an export or in `news_trust.json`.
- **Sequence:** it only goes up, including after the clock is set back and after an older vault is reopened.
- **Export contents:**
  - only publishable items, with the 13 public fields; pending, rejected, unticked and moved-back items are absent;
  - no private text.
- **Valid authentication:** a fine-grained token connects.
- **Invalid authentication:**
  - classic `ghp_`, app, empty, spaced and malformed tokens are refused **before any request**;
  - a wrong or expired token gives a 401 message;
  - the token is never in a URL or body; it is sent only as `Authorization: Bearer`.
- **Wrong repository and branch:**
  - refused: another name (including `Arnavdev11/stock` and a case change), a public repository, an archived
    repository, no push permission, a missing repository, a missing branch, and a 403;
  - only the 5 fixed addresses are ever called, and the target constants are frozen.
- **Malformed JSON:**
  - re-formatted files, duplicate keys, trailing bytes, floats, NaN, extra or missing fields;
  - a wrong count, sequence, audience or format; oversized files;
  - HTML in fields, `javascript:` links;
  - tampered items, a recomputed hash, another key, a pinned key, a flipped signature and an invalid key.
  - Each is checked in JavaScript (the Publisher) **and** in Python (the website build).
- **Private-field rejection:** each of the 16 private field names, and any unknown field, in a **validly signed** file, is
  refused in both languages. A boolean in place of a number is refused in Python.
- **Duplicate news:**
  - an identical re-publish is blocked (no commit);
  - changed items, removed items and possible duplicates each need their own tick;
  - near-identical headlines from the same company within 3 days, and the same link, are flagged;
  - repeated ids are refused.
- **Replay:**
  - at the Publisher, older exports and a different file with the same number are blocked;
  - at the website build, the 25 Python cases cover:
    - first publication;
    - newer;
    - same again (no freshness check);
    - replay against the live anchor, and against the cache anchor only;
    - a stale live anchor (the higher anchor wins);
    - equal numbers with different content;
    - conflicting anchors;
    - stale and future exports;
    - the `minimum_sequence` floor;
    - abort when no anchor can be read (5 combinations);
    - keeping the live publication;
    - refusing a tampered live snapshot;
    - the display gate;
    - the command line (exit code 2 on abort).
- **API errors:** primary and secondary rate limits and 429 (with the wait time), 409, 422, 5xx, redirects, network failure,
  timeout, a stale `sha` at commit (no commit), an unexpected commit answer, and a commit link to another host (not shown).
- **Large and non-ASCII files:**
  - a file on GitHub over 1 MB is read raw;
  - a file on GitHub that is invalid or signed by another key needs a replace tick;
  - non-ASCII text is committed as exact UTF-8.
- **Cross-language:**
  - WebCrypto signatures verify in the pure-Python verifier;
  - canonical JSON is byte-identical in JavaScript and Python;
  - the pure-Python P-256 matches the `cryptography` package on 12 random keys (test-only use).
- **Static checks:**
  - the Publisher CSP allows exactly `https://api.github.com`;
  - the News Admin CSP is still `connect-src 'none'` and names no GitHub address;
  - no storage APIs, cookies, `eval`, HTML insertion or other hosts appear in the Publisher code;
  - the Publisher UI never touches the vault, and every source compiles;
  - no workflow, and not `index.html`, references the publisher, `stocklens-news`, the trust file or the deploy key.
- **Browser (46 steps):** the whole flow in both pages, plus:
  - lock and unlock, and a reopened vault;
  - the token forgotten after a publish, on idle and on a failed check;
  - the token absent from the page;
  - no storage in either page;
  - no request to any host other than `api.github.com`, and none at all from the News Admin;
  - fetch and images to other hosts failing. **Correction (13 December):** this is not proof that the CSP blocked them,
    because the test's request router blocked every non-GitHub request too. Only the static CSP checks are conclusive;
    see SECURITY.md "How strong the CSP evidence is".
  - a stale export refused when the clock is moved 97 hours on.

## Files and SHA-256

| File | SHA-256 |
|---|---|
| `news_admin_web/StockLensNewsAdmin.html` (1.1.0, development) | `51071e5a1cb593a34d53e3c3d99b726521ee32d1fd89787037b1256f0172225f` |
| `news_publisher_web/StockLensNewsPublisher.html` (1.0.0, development) | `a35cad1842037db05c10c1ab91e5d5dac7169b2519f398d490e1302a3c52d3ac` |
| `news_admin_web/StockLensNewsAdmin-Final.html` (1.0.1, delivered, unchanged) | `34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b` |
