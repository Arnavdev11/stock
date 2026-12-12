# Publisher and signed export: security notes

**Status: development. NOT cleared for real use.** Clearance needs the Windows Microsoft Edge checks in
[EDGE_TEST.md](EDGE_TEST.md), run on your own computer, and one test publish to the real `stocklens-news` repository with your
own token (approval step 4). Neither has been done.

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
| Replay of an old export | Signed sequence; the Publisher refuses older and identical exports; the website build refuses older ones against an anchor the token can't write | The limits are listed in REPLAY_PROTECTION.md §6 |
| Unauthorised publishing | Private repository, no collaborators, 2FA, scoped token, signing key only in the vault | Account takeover (below) |
| Duplicates | Stable ids, diff by id, duplicate warnings with ticks; the build refuses repeated ids | Two genuinely different reports stay separate |
| Exposure of private notes | Only `publicRecord()` output is signed; private and unknown fields are refused at every layer | — |
| Compromised Publisher HTML | Check its SHA-256 (SHA256SUMS.txt); it holds no private data; altered items fail the signature at the build; pinned build option | A tampered page could misuse the token inside `stocklens-news` (denial of service only) |
| GitHub account compromise | Passkey 2FA; few tokens; the signing key isn't on GitHub | Whoever controls the account controls `Arnavdev11/stock` itself |

## New dependency

None. The Python verifier is standard-library only, with its own P-256 verification. It is cross-checked in tests against
the `cryptography` package when that happens to be installed.
