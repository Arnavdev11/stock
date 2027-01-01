# News Admin → getstocklens.in: the signed daily-edition feed

**Status: configured and public display enabled on `main` after the owner's separate approval (2026-12-21).** The production `news_feed_trust.json` is committed. Both site deployment workflows enable display only in the signed daily-editions step; the older `news_publisher_web` gates remain closed. The live feed was independently verified at feed version 1 with one edition dated 2026-12-21. The read-only verification workflow deliberately forces its own display gate to `"false"` and writes no website news file.

## How an edition reaches the site

```
offline News Admin (signs, vault key)
   → Sender page → Phase 1 Worker (verifies signature, time, replay; atomic ledger)
   → public static feed  https://<project>.pages.dev/v1/feed.json + v1/editions/<sha>.json
   → website build step  news_feed/ci/feed_step.sh  (this folder)
        fetch (HTTPS only, size and time limits)
        verify EVERY edition again against the key pinned in THIS repository (news_feed_trust.json)
        replay rules against the last verified snapshot (live site, then build cache)
        write out/news_editions.json only if NEWS_PUBLIC_DISPLAY_APPROVED is exactly "true"
   → the #news page reads only that same-origin file and shows each item as escaped text
```

The browser never contacts the feed, the Worker or any other site for news.

## Security properties

| Property | How |
|---|---|
| **Independent signature verification** | `edition_feed.check_edition_text()`: exact canonical text (Phase 1 rule), structure, the Phase 1 text rules, `payload_sha256`, ECDSA P-256 with the website's own audited verifier (`news_admin/publication.py`). |
| **Separately pinned key** | `news_feed_trust.json` lives in this repository and is independent of the Worker's `TRUSTED_KEYS`. Both pins must agree for news to appear. |
| **Replay / rollback** | The floor is the newest verified snapshot (live site's `out/news_editions.json`, then the build-cache copy) or the trust file's `min_feed_version` / `min_sequence`. Refused: an older `feed_version` or `last_sequence`, any date going back to an older edition, and the same `feed_version` with different editions. |
| **Index ↔ file consistency** | Every index entry must match its file (hash, date, sequence); paths are fixed (`v1/editions/<sha>.json`); one entry per date, newest first; only published editions. |
| **Time** | No edition dated more than 1 day ahead; nothing signed in the future (10 minutes of clock tolerance); editions older than 30 days are dropped. |
| **Safe conversion** | The display file holds only signed values. The item text is kept byte for byte, together with the exact signed edition so that anyone can re-verify. The six dedicated Phase 1 categories retain their existing sections; `expansion-capex`, `bulk-deals`, `block-deals`, `insider-trading` and `other` map to **Other Corporate Announcements**. Nothing is invented: no company, symbol or link. |
| **Approval gates kept** | Only items approved in News Admin (rights and duplicate gates) can be signed. The Worker re-verifies. Nothing is displayed without the trust file **and** `NEWS_PUBLIC_DISPLAY_APPROVED: "true"`. |
| **Fail closed** | Any failure means the last verified snapshot is carried forward (re-verified now); with none, there is no news file. An unknown replay floor (snapshot unreadable, no cache) accepts nothing new. The step never fails the website build. |
| **Browser** | `index.html` re-checks every item (known section, positions in order, no control, bidirectional or BOM characters, no edge spaces) and inserts text escaped. Unknown formats are ignored. |

**Residual risks:**
- **The feed index is unsigned (Phase 1 design).** Someone controlling `pages.dev` cannot forge or alter news, and cannot roll it back past the floor. They could hide an edition by publishing a higher-`feed_version` index without it: a denial of display, not a forgery.
- **First deploy relies on the pinned minimums.** With no snapshot anywhere, the replay floor comes only from the trust file's minimums. Set them from the live feed when enabling: `min_feed_version` = its `feed_version`, `min_sequence` = its lowest edition sequence.
- **Key rotation needs coordination.** Rotating the News Admin key means updating both pins: the Worker's `TRUSTED_KEYS` and `news_feed_trust.json`. During the overlap, keep the old key listed in both until its editions leave the 30-day window.

## Files

- `edition_feed.py`: the verification, replay decision and display file (standard library; no network).
- `ci/feed_step.sh`: the build step: fetch, decide, write, update the cache anchor.
- `dev/make_fixtures.mjs`: regenerates `tests/fixtures/news_feed/` with the real Phase 1 code (throwaway keys).
- `dev/e2e_demo.mjs`: the local end-to-end demonstration: News Admin, the real Phase 1 Worker (`wrangler dev --local`), the build step and the page in Chrome.
- Tests:
  - `test_news_feed.py` (27);
  - `tests/test_news_editions_view.js`;
  - the updated `tests/test_news_dashboard.js`, `test_nav_redesign.py` and `test_news_admin_web.py`.
- `tests/approved_news_editions_edits.json` + `guard_update_yml.without_news_editions()`: the page edits, recorded like every earlier approved page change.

## Production deployment record and operation

1. **Phase 1 first.** Deploy the Phase 1 Worker and Pages feed (stocklens-news `docs/SETUP.md`), with `PUBLISHING_ENABLED = "false"`. Confirm that `/v1/status` reports `configured:true`.
2. **Trusted key on the Worker.** Put the News Admin **public** key (Vault → Save trusted-keys.json) in the Worker's `TRUSTED_KEYS`, enable publishing, and send one real edition with the Sender. Check it with `node tools/check-feed.mjs https://<project>.pages.dev trusted-keys.json`.
3. **Merge this branch.** Review and merge `feat/news-edition-feed` (the page change, the tests, `news_feed/`). Nothing shows yet: no trust file, gate `"false"`.
4. **Workflow wiring: done on this branch, dormant.** In `update.yml` and `market_data.yml`, between the existing news steps and "Upload Pages artifact":
   1. restore `news-feed-anchor` (read-only);
   2. `bash news_feed/ci/feed_step.sh _site` with `NEWS_PUBLIC_DISPLAY_APPROVED: "false"`;
   3. in `update.yml` only, save `news-feed-anchor`.

   Every step runs only if `news_feed_trust.json` exists. `publish_site_only.yml` refuses to run once that file exists. The guard tests were extended on purpose: `test_news_workflows.NewsEditionsWiring`, the editions-anchor exception in `test_cache_isolation.py` (the same rule as `news-anchor`), and the step and cache-save counts.
5. **Commit the trust file.** Commit `news_feed_trust.json`: format `stocklens-news-feed-trust`, the public key, and `feed_url` = `https://<project>.pages.dev`. Set `min_feed_version` = the live feed's `feed_version` (this blocks rolling back to an older feed). Set `min_sequence` = the LOWEST sequence among the editions currently in the feed, or 1 if none; it applies to every edition, so the feed's `last_sequence` would wrongly refuse older dates. The production kit's `make-trust.mjs` writes it from the live feed. Run the workflow once: the log must show `"decision": "publish"` with the gate closed, and no news file.
6. **Open the display gate — owner-approved and configured on 2026-12-21.** The `News editions - fetch, verify and decide` step in each of `update.yml` and `market_data.yml` now sets `NEWS_PUBLIC_DISPLAY_APPROVED: "true"`; the old publisher workflow remains closed. Unit tests and the read-only live-feed verifier enforce this exact scope. Run a site deployment after the merge and check `https://getstocklens.in/#news`.

## Rollback

- **Hide news immediately:** set `NEWS_PUBLIC_DISPLAY_APPROVED` back to `"false"` and run the website workflow. The step removes `out/news_editions.json`, and the page shows the empty state. Nothing else on the site changes.
- **Disable the integration:** delete `news_feed_trust.json` (the step becomes dormant and removes the file) or revert the workflow wiring commit.
- **Withdraw one day's news:** sign a withdrawal in News Admin and send it. The Worker removes the date, and the next website build drops it (replay rules allow removals at a higher `feed_version`).
- **Remove the page code:** revert the merge of `feat/news-edition-feed`. The guards return to the earlier pinned page.
- **Suspected key compromise:** remove the key from `news_feed_trust.json` **and** from the Worker's `TRUSTED_KEYS`. Rotate the key in News Admin, pin the new public key in both, and raise `min_sequence` above the last legitimate sequence.
