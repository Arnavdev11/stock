# Replay protection: how the website build knows the last accepted publication

**Status:** implemented in the website build, but **dormant**.
* `update.yml` and `market_data.yml` run the news steps only when `news_trust.json` (your public signing key) is committed
  to `Arnavdev11/stock`. It isn't committed yet, so today nothing about news runs or is published.
* The display gate `NEWS_PUBLIC_DISPLAY_APPROVED` is `"false"` in both workflows.

The decision code is `news_admin/publication.py`, and the workflow step is `news_publisher_web/ci/news_step.sh`.

The owner's decisions are in force: R1 (no automatic replay fallback), R3 option A (only `update.yml` accepts) and R2
(no persistent third anchor yet). Section 6 lists what was deferred.

## 1. The problem

Anyone who holds the Publisher's token can write any file to `Arnavdev11/stocklens-news`. That includes an **older export
that was validly signed**, such as one that still holds an item you later withdrew. Its signature is genuine, so checking
signatures alone would accept it again. A sequence number or timestamp kept only in `stocklens-news` doesn't help either,
because the same token can rewrite it.

So the website build keeps a record of the **last accepted publication**, somewhere the news token cannot write.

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

* **`sequence`** is `max(last sequence in the vault + 1, current time in milliseconds)`, so every new export carries a
  higher number. It is signed, so nobody without the private key can raise it.
* **`exported_at`** is used for freshness: a new publication must be no more than `max_age_hours` (96) old.
* **`audience`** binds the signature to this website.
* **Canonical form:** keys sorted, no whitespace, UTF-8. JavaScript and Python produce the same bytes, and the tests
  check this.
* **Committed byte for byte:** the Publisher commits the export file unchanged to `news/approved_news.json`.

## 3. Where the trusted state lives (none of it is writable with the news token)

| Source | What it holds | Who can write it |
|---|---|---|
| **Trust file** `news_trust.json` in `Arnavdev11/stock` (not committed yet) | Pinned public key and `key_id`, `audience`, `minimum_sequence`, `max_age_hours`; in **version 2** also `bootstrap_payload_sha256` and `bootstrap_expires_at` (both `null`, or both set) | Only you, by a commit to `Arnavdev11/stock` |
| **Live anchor** `out/news_state.json` on the published site | `sequence` and `payload_sha256` of the last accepted publication, `key_id`, `accepted_at` | Only the website's own deploy |
| **Cache anchor**: an Actions cache entry in `Arnavdev11/stock`, key `news-anchor-<sequence>-<run id>` | The same JSON as the live anchor | Only `update.yml` saves it, and only when it accepts a new publication |
| **Live publication** `out/news.json` on the published site | The last accepted signed publication (only while display is on) | Only the website's own deploy |

**Trust file versions:**
* **Version 1** (what the News Admin's **Download the public key (news_trust.json)** produces) has no bootstrap. On its
  own it never lets news start. That is fail-closed, as intended.
* **Version 2** adds the two bootstrap fields.

## 4. How the build decides (`decide()` in `news_admin/publication.py`)

**Modes (R3 option A)**
* **`accept`:** used only by `update.yml`. It may accept a new publication.
* **`carry-forward`:** used by `market_data.yml`.
  * It never reads a candidate: the workflow doesn't check out `stocklens-news`, has no deploy key, and the command
    refuses a `--candidate` argument.
  * It never creates an anchor.
  * It only re-deploys the live publication when that publication passes every check **and** matches the effective
    anchor exactly.
  * It always carries the anchor forward.

**Rules, in order**

1. **No trust file:** news isn't set up, and nothing about news runs. The workflows check this before any news step.
2. **Effective anchor:** the higher sequence of the readable anchors.
   * If two anchors have the same sequence but different hashes, nothing new is accepted. This is existing behaviour; its
     final handling is deferred.
3. **No anchor can be read** (every status is `error`, or one is `error` and the other `absent`): **abort**.
   * The news step exits with code 2 and the deploy doesn't run, so the live site and its anchor stay unchanged.
   * This is existing behaviour, kept as is (R5 deferred).
4. **The candidate must pass full validation:**
   * size;
   * strict canonical JSON and the exact envelope;
   * format, version and audience;
   * the pinned key, the recomputed `payload_sha256` and the signature;
   * `count`, and the 13 public fields per item (private or unknown fields are refused);
   * no repeated ids.
5. **Accept** (in `accept` mode only):
   * **New publication:** `sequence > anchor.sequence`, `sequence >= minimum_sequence`, and fresh (no more than 96
     hours old, no more than 10 minutes in the future).
   * **Same publication again:** `sequence == anchor.sequence` and the same hash.
   * **No anchor at all (R1):** **only** the owner-named bootstrap publication is accepted. Its SHA-256 of the canonical
     payload, **recomputed from the verified content**, must equal `bootstrap_payload_sha256`. The build time must be
     before `bootstrap_expires_at`, and `sequence >= minimum_sequence` must hold.
   * Without a valid bootstrap, nothing is accepted: news **fails closed**, and the rest of the site deploys normally.
   * Once an anchor exists, the bootstrap fields are ignored.
6. **Everything else is refused:**
   * a lower sequence (replay or rollback);
   * an equal sequence with a different hash;
   * a stale new export;
   * an invalid file;
   * no anchor and no valid bootstrap.

   **After a refusal:** the build re-deploys the live publication, but only if it is valid **and** matches the anchor
   exactly. Otherwise no news is deployed.
7. **Output:**
   * `out/news_state.json`: the new or carried anchor, deployed whenever an anchor exists.
   * `out/news.json`: deployed only when the display gate is exactly `"true"`. It is `"false"` today.
   * In `update.yml`, a new cache anchor when a new publication is accepted. It is saved in the **build job**, before
     the deploy job, as planned in section 7.
   * Readable reasons for every decision, in the build log.

**What this means:**
* With the news token alone, an attacker can only delay updates (a denial of service, visible in the log).
* They can't make the website go back to an older publication, show anything you didn't sign, or start news without
  your bootstrap.

## 5. Why two anchors

* **The live anchor** survives a cache being evicted.
* **The cache anchor** covers a live fetch that fails or returns a stale copy. The fetch also adds a unique query string.
* **The higher anchor wins.** The deploy is aborted only when **no** anchor can be read.

**A known gap:** `actions/cache/restore` doesn't report a cache-service error separately; it looks like a miss
(`absent`). With R1 this is safe: if both anchors look absent, news fails closed and is never accepted automatically.

## 6. Limits that remain, and deferred decisions

* **Losing both anchors (R2 deferred).** Both anchors are temporary.
  * **How they get lost:** the deployed state file disappears if any deploy path omits it, and cache entries are deleted
    by hand or evicted after 7 days unused.
  * **Effect:** since R1, losing both **no longer opens a replay window**. News simply stays off until you commit a
    fresh bootstrap (a version 2 trust file naming the current publication, with a near expiry).
  * **Cost:** that commit is a production change each time. A persistent third anchor would make this rarer, and it is
    deferred.
* **Concurrent deploys (R3 option A, residual).** `update.yml` (group `stocklens-ledger`) and `market_data.yml` (group
  `stocklens-market`) can still run at the same time; the concurrency groups were not changed.
  * **What can happen:** if a manual `market_data.yml` run reads anchor N, `update.yml` then deploys N+1, and
    `market_data.yml` deploys last, the site shows N, with live anchor N, until the next `update.yml` run.
  * **It heals itself:** the cache anchor N+1 is higher, so N+1 is accepted again.
  * **An attacker can't cause this:** `market_data.yml` never reads a candidate, and `update.yml` requires a sequence
    above the highest anchor. The exception would need a cache-save failure **and** this race **and** a stolen token at
    the same time.
  * **Operating rule:** don't start `market_data.yml` by hand while `update.yml` is running. The same race already
    exists today for the market data files.
* **A signed export that was never published.** If someone gets both that file and the token, they can publish it
  within 96 hours, while it is newer than the anchor. Delete unused exports; a newer export supersedes it.
* **Deferred, with existing behaviour kept:**
  * **R4, the order of the cache save:** the save happens in the build job, before the deploy, as originally planned.
    The open questions (a failed deploy after the save, CDN lag) are still to be decided.
  * **R5, unreadable anchors:** the build aborts the whole deploy, so the market data isn't published either until an
    anchor can be read.
  * **Conflicting anchors:** existing behaviour (nothing new is accepted).
  * **An invalid trust file:** the command fails, so the build stops and nothing is deployed until the file is fixed.
    `test_news_workflows.py` loads a committed trust file, so the test run catches a malformed one before it is merged.
  * **Bootstrap window:** no maximum distance of `bootstrap_expires_at` into the future is enforced. Choose a near
    expiry, such as 24 hours.
* **Control of your GitHub account or of the `getstocklens.in` DNS** defeats these controls. Use passkey two-factor
  authentication.
* **The signing key** is protected by your vault password. **Never** use the Edge-test key `k_b23562049910c864` or its
  test vault for real publishing; the tests refuse it in `news_trust.json`.

## 7. What is in the workflows now, and what you still need to do

**Implemented (dormant until `news_trust.json` exists), between "Build site folder" and "Upload Pages artifact":**
* **Both workflows:**
  * check that `news_trust.json` exists;
  * restore the newest `news-anchor-` cache (read-only);
  * run `news_publisher_web/ci/news_step.sh`. It reads the live `news_state.json` and `news.json` with `curl`
    (200 = ok, 404 = absent, anything else = error), runs `decide`, and stops the deploy on exit code 2.
* **`update.yml` only:**
  * check out `Arnavdev11/stocklens-news` with the secret `NEWS_REPO_DEPLOY_KEY`, sparse (`news/approved_news.json`
    only), without persisted credentials, and without stopping the build if it fails;
  * use `accept` mode;
  * save a new cache anchor.
* **`market_data.yml`:** `carry-forward` mode only, with no news-repository access and no cache save.
* **No new permissions.**
* **`test_news_workflows.py`** fails if:
  * any workflow other than `update.yml` can accept;
  * `market_data.yml` gains news-repository access or a cache save;
  * the display gate is opened;
  * a workflow that deploys Pages lacks the news step;
  * a test key is trusted.

**Still to do, each by you or with your separate approval:**
1. Create the private `Arnavdev11/stocklens-news` repository.
2. Add its read-only deploy key: the public half in `stocklens-news`, the private half as the Actions secret
   `NEWS_REPO_DEPLOY_KEY` in `Arnavdev11/stock`.
3. Create the **real** publishing key in your real vault, and make the first real export.
4. Commit `news_trust.json`, version 2, naming that first publication's `payload_sha256` with a near expiry.
5. Publish it with the Publisher. The next `update.yml` run accepts it, and the anchor chain starts.
6. Separately approve the website's news sections and opening the display gate, including the decision on NSE and BSE
   rights.

## 8. How this is tested

* **`test_news_publication.py`:**
  * signatures made by the News Admin's own WebCrypto code, checked by the Python verifier;
  * replay, rollback, conflicts, stale and future exports, abort, the floor, the display gate and tampering;
  * private, unknown and repeated fields;
  * **R1:**
    * no automatic first publication;
    * an exact bootstrap before its expiry is accepted; refused at and after expiry;
    * old, newer and unpublished exports are refused against a named bootstrap;
    * a claimed digest doesn't help;
    * no anchor loss reopens a window;
    * the version 2 trust-file checks;
  * **R3:** carry-forward never accepts, and re-deploys only the exact anchored and verified publication.
* **`test_news_workflows.py`:**
  * the structure of both workflows;
  * `news_step.sh` run end to end against a local-only server on 127.0.0.1 standing in for the site: bootstrap,
    expired bootstrap, replay, carry-forward, a mismatched live publication, an unreadable anchor (exit 2), and the
    cache-anchor fallback.
