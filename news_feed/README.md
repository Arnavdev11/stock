# News Admin → getstocklens.in: the signed daily-edition feed

**Status: local feature branch `feat/news-edition-feed`. Not merged, not deployed, dormant.** Nothing runs until the owner commits `news_feed_trust.json` and wires the build step into the workflows (below). The display gate `NEWS_PUBLIC_DISPLAY_APPROVED` stays `"false"`.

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
| **Safe conversion** | The display file holds only signed values. The item text is kept byte for byte, together with the exact signed edition so that anyone can re-verify. The Phase 1 category maps to a website section (`mergers-jvs` → `mergers`). Nothing is invented: no company, symbol or link. |
| **Approval gates kept** | Only items approved in News Admin (rights and duplicate gates) can be signed. The Worker re-verifies. Nothing is displayed without the trust file **and** `NEWS_PUBLIC_DISPLAY_APPROVED: "true"`. |
| **Fail closed** | Any failure means the last verified snapshot is carried forward (re-verified now); with none, there is no news file. An unknown replay floor (snapshot unreadable, no cache) accepts nothing new. The step never fails the website build. |
| **Browser** | `index.html` re-checks every item (known section, positions in order, no control, bidirectional or BOM characters, no edge spaces) and inserts text escaped. Unknown formats are ignored. |

**Residual risks:**
- **The feed index is unsigned (Phase 1 design).** Someone controlling `pages.dev` cannot forge or alter news, and cannot roll it back past the floor. They could hide an edition by publishing a higher-`feed_version` index without it: a denial of display, not a forgery.
- **First deploy relies on the pinned minimums.** With no snapshot anywhere, the replay floor comes only from the trust file's minimums. Set them to the live feed's values when enabling.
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

## Production deployment (owner approval required at each step; not done)

1. **Phase 1 first.** Deploy the Phase 1 Worker and Pages feed (stocklens-news `docs/SETUP.md`), with `PUBLISHING_ENABLED = "false"`. Confirm that `/v1/status` reports `configured:true`.
2. **Trusted key on the Worker.** Put the News Admin **public** key (Vault → Save trusted-keys.json) in the Worker's `TRUSTED_KEYS`, enable publishing, and send one real edition with the Sender. Check it with `node tools/check-feed.mjs https://<project>.pages.dev trusted-keys.json`.
3. **Merge this branch.** Review and merge `feat/news-edition-feed` (the page change, the tests, `news_feed/`). Nothing shows yet: no trust file, gate `"false"`.
4. **Wire the step into the workflows.** These are protected files: record the change in `tests/approved_workflow_changes.json`, and adjust `test_news_workflows.py` on purpose. Then:
   - in `update.yml`, between "build the site folder" and "Upload Pages artifact", add:
     1. `actions/cache/restore@v4` for `news-feed-anchor` (key `news-feed-anchor-restore-${{ github.run_id }}`, restore-keys `news-feed-anchor-`);
     2. `run: bash news_feed/ci/feed_step.sh _site` with `env: NEWS_PUBLIC_DISPLAY_APPROVED: "false"`;
     3. `actions/cache/save@v4` for `news-feed-anchor` (key `news-feed-anchor-${{ github.run_id }}`).
   - Add the same step (restore and run; save optional) to every other Pages-deploying workflow (`market_data.yml`), so that a deploy from it keeps the news.
   - `publish_site_only.yml` must refuse while `news_feed_trust.json` exists, as it already does for `news_trust.json`.
5. **Commit the trust file.** Commit `news_feed_trust.json` (format `stocklens-news-feed-trust`, the public key, `feed_url` = `https://<project>.pages.dev`, `min_sequence` / `min_feed_version` = the live feed's `last_sequence` / `feed_version`). Run the workflow once: the log must show `"decision": "publish"` with the gate closed, and no news file.
6. **Open the display gate.** Separate approval: change `NEWS_PUBLIC_DISPLAY_APPROVED` to `"true"` in the workflow steps, and update the guard tests that pin `"false"`. Check `https://getstocklens.in/#news`.

## Rollback

- **Hide news immediately:** set `NEWS_PUBLIC_DISPLAY_APPROVED` back to `"false"` and run the website workflow. The step removes `out/news_editions.json`, and the page shows the empty state. Nothing else on the site changes.
- **Disable the integration:** delete `news_feed_trust.json` (the step becomes dormant and removes the file) or revert the workflow wiring commit.
- **Withdraw one day's news:** sign a withdrawal in News Admin and send it. The Worker removes the date, and the next website build drops it (replay rules allow removals at a higher `feed_version`).
- **Remove the page code:** revert the merge of `feat/news-edition-feed`. The guards return to the earlier pinned page.
- **Suspected key compromise:** remove the key from `news_feed_trust.json` **and** from the Worker's `TRUSTED_KEYS`. Rotate the key in News Admin, pin the new public key in both, and raise `min_sequence` above the last legitimate sequence.
