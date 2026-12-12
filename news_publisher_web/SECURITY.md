# Publisher and signed export: security notes

**Status (13 December 2026): not yet used for real publishing.**
* The Windows Edge checks were run by you on 12 December; EDGE_TEST.md records the results.
* E10 and E11 are not clean passes (see below), and no real publish has been made.
* The website build's news steps exist but are **dormant** until `news_trust.json` is committed (REPLAY_PROTECTION.md).

## Browser behaviour you should know about (added after the Edge tests)

* **CORS preflight.** Every Publisher call to `api.github.com` sends `Authorization`, so the browser first sends an
  `OPTIONS` **preflight** to the same address.
  * **What it carries:** no token value, no cookies and no body. It only lists header *names*
    (`Access-Control-Request-Headers: authorization, …`), and it can't change anything.
  * **What GitHub sees:** your IP address, the time, your browser and the repository path.
  * **Confirmed in Edge (E10):** one such preflight reached `api.github.com` (204) while the main request had failed.
  * This is inherent to calling the GitHub API from a browser.
* **Edge's DevTools "Offline" setting is not an isolation method.** It stopped the main request but **not** the preflight.
  To be truly offline, the whole computer must be offline.
* **During real publishing, close DevTools.** The Network panel shows the request headers of the GET and PUT calls,
  including `Authorization: Bearer <your real token>`. Never screenshot those requests, and never export them as HAR.
* **Test key versus real key.** The Edge-test vault and key `k_b23562049910c864` are for testing only. They must never sign
  a real publication or appear in `news_trust.json`; `test_news_workflows.py` refuses that key.
* **The token in memory** can't be wiped (JavaScript strings are immutable); the page drops its only reference. The idle
  timer can fire up to about a minute late in a background tab, and doesn't run while the computer sleeps.

## How strong the CSP evidence is

* **Static checks, strong:** the exact CSP text of both built pages (News Admin `connect-src 'none'`; Publisher only
  `connect-src https://api.github.com`), hashes only, no `unsafe-*`, no wildcards, one script block.
* **Automated browser checks, not conclusive:** in those harnesses, every non-GitHub request was also blocked by the test's
  own request router, and the News Admin check doesn't *require* the CSP console message. They don't, by themselves, prove
  that the CSP did the blocking.
* **Edge (E11), inconclusive:** the News Admin showed the CSP refusal message, but Offline mode was on. The Publisher half
  was not run.
* **A stronger check is a later step:** a hermetic test that blocks every name lookup inside Chrome and requires
  `securitypolicyviolation` events for loopback targets. It isn't implemented.

## What changed in the offline News Admin (1.0.1 → 1.1.0)

* **The CSP is unchanged:** `connect-src 'none'` and nothing else loosened. A test checks that the page names no GitHub address.
* **New Publishing tab:**
  * **Create the publishing key:** WebCrypto ECDSA P-256. The new private key is immediately wrapped with the vault's
    AES-256-GCM data key (`wrapKey`, additional data binds the key id and the public key). Only the wrapped bytes are
    kept, inside the encrypted vault, so the plain private key never enters JavaScript.
  * While the vault is open, the key is unwrapped as a **non-extractable, sign-only** `CryptoKey`. Tests check that
    `exportKey` fails. The key is dropped when the vault locks.
  * **Export for publishing:** signs a canonical snapshot of the publishable records, with a sequence number that only
    goes up.
* **The vault's data key gains two usages**, `wrapKey` and `unwrapKey`. That is the only change to the vault code. Vault
  files from 1.0.x still open.
* **Two new download files:**
  * the signed export, which holds the 13 public fields per record and nothing private;
  * `news_trust.json`, which holds the public key only.

## Publisher page

* **CSP:** `default-src 'none'; connect-src https://api.github.com`. Scripts and styles are allowed by hash only. Images,
  frames, forms, workers and `base` are `'none'`. The page sends no referrer.
* **Fixed target:**
  * the target is frozen constants; GitHub API calls come from a frozen allow-list of 6 routes (5 distinct addresses);
  * requests are sent with `credentials: "omit"`, `redirect: "error"`, `cache: "no-store"` and a 20-second timeout.
* **Repository checks before any write:**
  * the exact `full_name`, `private: true`, not archived, `permissions.push`, and that branch `main` exists;
  * it refuses anything else and forgets the token.
* **Handling the file on GitHub:**
  * the current file is untrusted input: it is parsed strictly and rendered as text;
  * if it is invalid or signed by another key, it needs an explicit "replace" tick;
  * the commit sends the previous `sha`, so a change after the preview gives a 409 and no commit.
* **After the commit:** the file is read back and compared byte for byte. A commit link is shown only if it points to
  `github.com/Arnavdev11/stocklens-news/commit/…`.
* **Token handling:** see README. The tests check that no request URL or body contains the token, and that no storage of
  any kind is used.

## Threats and where they are handled

| Threat | Handled by | What remains |
|---|---|---|
| Token theft | Token scoped to one repository and expiring; memory only; **signatures**: a thief can't sign, and the website build refuses unsigned or replayed files | A thief can freeze updates (write garbage), which shows in the build log; revoke the token |
| Wrong repository | Constant target; exact name, private and push checks; the token can't see other repositories | — |
| Malicious news data | Strict canonical bytes; 13 fields only; text checks; checked in the Publisher, in the build, and (later) in the browser | False news signed by you; your review is the control |
| Replay of an old export | Signed sequence; the Publisher refuses older and identical exports; the website build refuses older ones against an anchor the token can't write; with no anchor, only your named, expiring bootstrap is accepted (R1) | REPLAY_PROTECTION.md §6 |
| Unauthorised publishing | Private repository, no collaborators, 2FA, scoped token, signing key only in the vault | Account takeover (below) |
| Duplicates | Stable ids, diff by id, duplicate warnings with ticks; the build refuses repeated ids | Two genuinely different reports stay separate |
| Exposure of private notes | Only `publicRecord()` output is signed; private and unknown fields are refused at every layer | — |
| Compromised Publisher HTML | Check its SHA-256 (SHA256SUMS.txt); it holds no private data; altered items fail the signature at the build; pinned build option | A tampered page could misuse the token inside `stocklens-news` (denial of service only) |
| GitHub account compromise | Passkey 2FA; few tokens; the signing key isn't on GitHub | Whoever controls the account controls `Arnavdev11/stock` itself |

## New dependency

None. The Python verifier is standard-library only, with its own P-256 verification. It is cross-checked in tests against
the `cryptography` package when that happens to be installed.
