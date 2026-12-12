# Replay protection: how the website build knows the last accepted publication

Status: **design plus a tested development prototype** (`news_admin/publication.py`). Nothing here is wired into
`update.yml`, `market_data.yml` or any other production workflow. That wiring is a later production step that needs your
separate approval; section 7 lists exactly what it would add.

## 1. The problem

Anyone who holds the Publisher's token can write any file to `Arnavdev11/stocklens-news`. That includes an **older export
that was validly signed**, such as one that still holds an item you later withdrew. Its signature is genuine, so checking
signatures alone would accept it again. A sequence number or timestamp that is kept only in `stocklens-news` doesn't help
either, because the same token can rewrite it.

So the website build needs a record of the **last accepted publication**, kept somewhere that the news token cannot write.

## 2. What is signed

Every export is a full snapshot, not a set of changes. It contains every item that should currently be on the website,
together with a signed counter:

```
{ "format": "stocklens-news-publication", "version": 1,
  "payload": { "audience": "getstocklens.in", "key_id": "k_<16 hex>", "sequence": 1765539600123,
               "exported_at": "2026-12-12T15:40:00+05:30", "count": 2, "items": [ <13-field records> ] },
  "payload_sha256": "<SHA-256 of the canonical payload>",
  "signature": "<ECDSA P-256 / SHA-256 signature of the canonical payload, raw r||s, base64>",
  "public_key": "<the signer's public key, SPKI, base64 (informational; the build uses its own pinned copy)>" }
```

* **`sequence`** is chosen by the News Admin as `max(last sequence in the vault + 1, current time in milliseconds)`.
  Each new export therefore carries a higher number than every earlier one, even if an older vault file was reopened
  (the clock still moves forward). It is inside the signed payload, so nobody without the private key can raise it.
* **`exported_at`** is used for freshness (section 4, rule 5).
* **`audience`** binds the signature to this website, so it can't be reused for anything else.
* **Canonical form:** JSON with keys sorted, no whitespace, UTF-8, and only JSON's own escaping. JavaScript and Python
  produce the same bytes, and the tests check this.
* The Publisher commits the export file **byte for byte** to `news/approved_news.json`. Nothing is merged or rewritten
  in transit, so the signature covers exactly what the website build reads.

## 3. Where the trusted state lives (none of it is writable with the news token)

| Source | What it holds | Who can write it |
|---|---|---|
| **Trust file** `news_trust.json` in `Arnavdev11/stock` (future production file) | Pinned public key and `key_id`, `audience`, `minimum_sequence`, `max_age_hours` (96) | Only you, by a commit to `Arnavdev11/stock` |
| **Live anchor** `https://getstocklens.in/out/news_state.json` | `sequence` and `payload_sha256` of the last accepted publication, `key_id`, `accepted_at` | Only the website's own deploy (`update.yml` / `market_data.yml` in `Arnavdev11/stock`) |
| **Cache anchor**: an Actions cache entry in `Arnavdev11/stock`, key `news-anchor-<sequence>` | The same JSON as the live anchor | Only workflows running in `Arnavdev11/stock` |
| **Live snapshot** `https://getstocklens.in/out/news.json` | The last accepted signed publication (only while display is on) | Only the website's own deploy |

The news token is scoped to `stocklens-news` alone, so it can't write any of these.

## 4. How the build decides (the function `decide()` in `news_admin/publication.py`)

**Inputs**
* The candidate: `news/approved_news.json` from `stocklens-news`, read with the read-only deploy key.
* The trust file.
* The live anchor, with its fetch status: `ok`, `absent` (HTTP 404) or `error`.
* The cache anchor, with its status: `ok`, `absent` or `error`.
* The live snapshot (optional).
* The current time.

**Rules, in order**

1. **No trust file** means news isn't set up yet. The build does nothing with news.
2. **Effective anchor**: the anchor with the higher sequence among those whose status is `ok`. If two anchors have the
   same sequence but different hashes, that is a conflict: the build accepts nothing new and keeps the higher record.
3. **No anchor could be read** (every status is `error`, or one is `error` and the other `absent`) means the build can't
   tell what was last accepted. The decision is **abort**: the news step fails, the deploy doesn't run, and the live site
   (with its anchor) stays exactly as it is. The next scheduled run tries again.
4. The candidate must pass full validation:
   * at most 4 MB, strict JSON with no duplicate keys, and the exact envelope and payload keys;
   * the right format, version and audience, and a `key_id` equal to the trust file's;
   * `payload_sha256` correct, and the signature valid against the pinned public key;
   * `count` equal to the number of items, and at most 5,000 items;
   * every item has exactly the 13 public fields and passes `validate_public()`, so any private or unknown field is
     refused;
   * no repeated ids.
5. **Accept the candidate** only in one of these cases:
   * `sequence > anchor.sequence`, `sequence >= minimum_sequence`, and the export is fresh: `exported_at` is no more than
     96 hours old and no more than 10 minutes in the future. This is a new publication.
   * `sequence == anchor.sequence` and `payload_sha256 == anchor.payload_sha256`. This is the same publication deployed
     again; no freshness check applies.
   * There is no anchor at all (both `absent`, which only happens before the first publication), `sequence >=
     minimum_sequence`, and the export is fresh. This is the first publication.
6. **Everything else is refused**:
   * a lower sequence (**replay or rollback**);
   * an equal sequence with a different hash;
   * a stale new export;
   * an invalid file.

   When the candidate is refused, the build falls back to the live snapshot. It uses that snapshot only if it is valid
   **and** exactly matches the anchor (same sequence and hash). If it doesn't, no news is deployed.
7. **Output**
   * `out/news_state.json`: the new anchor if the candidate was accepted, otherwise the unchanged effective anchor.
     It is always deployed when an anchor exists, so the chain of anchors never breaks.
   * `out/news.json`: the accepted candidate or the fallback snapshot. It is deployed only when the display gate
     `NEWS_PUBLIC_DISPLAY_APPROVED` is `"true"`. Separately, the website filters it to the last 30 days.
   * A new cache entry `news-anchor-<sequence>` whenever a new sequence is accepted.
   * Readable reasons for every decision, written to the build log.

**What this means:** with the news token alone, an attacker can delay updates by writing garbage or an old file. That is
a denial of service, which shows up in the build log. They can never make the website go back to an older
publication, and never show content that you didn't sign.

## 5. Why two anchors

* **The live anchor** survives a cache being evicted. Caches that go unused for 7 days are removed; this one is read
  twice a day.
* **The cache anchor** covers the case where the live fetch fails or returns a stale copy. The fetch adds a unique query
  string so the CDN doesn't serve its cache, and in any case the higher of the two anchors wins.
* The deploy is aborted only when **both** anchors can't be read.

## 6. Limits that remain (stated plainly)

* **Losing both anchors.** If the live state file and the cache entry are both lost, for example because someone deploys
  the site by a path that doesn't carry the state, the build starts again from `minimum_sequence`. A replay is then
  possible only of an export that is **at most 96 hours old**, and only once. To close this, raise `minimum_sequence` in
  the trust file.
* **A signed export that was never published.** If you export, decide not to publish, and someone later gets both that
  file and the token, they can publish it within 96 hours. To avoid this, delete exports you don't use. Making a new
  export (a higher sequence) also supersedes it at once.
* **A concurrent deploy.** `update.yml` (group `stocklens-ledger`) and `market_data.yml` (group `stocklens-market`) are in
  different concurrency groups, so they can deploy at the same time. The production change must run their news steps
  under one shared group; otherwise a tightly timed swap could roll back exactly one step.
* **Control of your GitHub account or of the `getstocklens.in` DNS.** Anyone who controls your GitHub account can change
  `Arnavdev11/stock` itself, and with it the trust file, the build and the site. No design within this repository can
  stop that; two-factor authentication with a passkey can.
* **The signing key.** It is protected by your vault password. Anyone who has the vault file **and** its password can
  sign new news.

## 7. What the later production step would add (not done; needs your approval)

The additional permissions required are **none**:
* The live anchor is read over anonymous HTTPS from the public site.
* Actions cache read and save need no `GITHUB_TOKEN` permission.
* The read-only deploy key was already part of the approved design.

The workflow changes needed later:
1. A new file `news_trust.json` in `Arnavdev11/stock` holding your public key. The News Admin shows it under
   **Publishing key → Copy public key**.
2. In `update.yml` and `market_data.yml`, inside the existing build step:
   * read the live anchor with `curl` (status 200 / 404 / other);
   * restore the newest `news-anchor-` cache;
   * check out `stocklens-news` with the deploy key, sparse, `persist-credentials: false`;
   * run `python -m news_admin.publication decide …`;
   * if it exits with code 2 (abort), stop before the deploy;
   * if a new sequence was accepted, save the cache entry.
3. Both workflows run their news steps under one shared concurrency group.
4. A test in `Arnavdev11/stock` that fails if any workflow deploying Pages is missing the news step, so the anchor chain
   can't be broken by mistake.

## 8. How this is tested now (development only)

`tests/test_news_publication.py` builds real signatures with the browser's own WebCrypto code (run in Node.js). It then
checks each rule above with the Python verifier:

* valid publications are accepted;
* replays and rollbacks are refused;
* an equal sequence with a different hash is refused;
* stale and future exports are refused;
* conflicting anchors are handled as described;
* abort happens when the anchor can't be read;
* the first publication works with and without `minimum_sequence`;
* the fallback to the live snapshot works;
* the display gate is respected;
* tampered payloads, hashes, signatures, keys and audiences are refused;
* private fields and unknown fields are refused;
* repeated ids are refused.
