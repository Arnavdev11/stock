# StockLens News Publisher (development, not yet in use)

Two separate single-file pages share the work:

| Page | Network | What it does |
|---|---|---|
| `news_admin_web/StockLensNewsAdmin.html` (1.1.0) | **None** (`connect-src 'none'`) | Review and approve news. Its **Publishing** tab creates your publishing key and downloads a **signed export** |
| `news_publisher_web/StockLensNewsPublisher.html` (1.0.0) | **`https://api.github.com` only** | Checks the signed export, shows exactly what would change, and with your confirmation commits it to `Arnavdev11/stocklens-news` |

The Publisher never opens a vault, never sees a private note and cannot change any item. It can't reach `Arnavdev11/stock` or
any repository other than `Arnavdev11/stocklens-news`.

**Status.** This is development only. The repository `stocklens-news`, the token, the website check and the website sections
don't exist yet. Nothing is published, and the live website is unchanged.

## One-time setup (later, by you)

1. **Create the private repository** `Arnavdev11/stocklens-news`, as in the Phase 2 design, section 1.
2. **Create the publishing key in the News Admin:**
   * go to **Publishing → Create the publishing key**, then **Save vault**;
   * note the key id (`k_…`).
   * The private half is stored only inside the encrypted vault. While the vault is open it can only sign, and it can't be
     copied out.
3. **Download the public key** with **Download the public key (news_trust.json)**. This file is public. It becomes the
   website's trust file in the later production step.
4. **Create a fine-grained personal access token** under GitHub → Settings → Developer settings:
   * resource owner `Arnavdev11`;
   * **Only select repositories → `stocklens-news`**;
   * Repository permissions: **Contents: Read and write** (Metadata: Read is added automatically). Nothing else;
   * expiry: 30 days or less.

## Publishing (each time)

1. In the News Admin, go to **Publishing**, tick the confirmation, then **Export for publishing**. You get
   `stocklens-news-publication-<number>.json`.
   * The export is a full snapshot of every item that is ready.
   * An item moved back to pending, or rejected, disappears from the website with the next export.
2. Open `StockLensNewsPublisher.html` and **choose the export file**. The page checks:
   * the exact signed bytes and every field;
   * that the 13-field records hold no private or unknown fields;
   * the signature, and that the export is less than 96 hours old.
3. Compare the **key id** it shows with the one in the News Admin.
4. Paste the token and click **Check the repository**. The page checks that the repository is exactly
   `Arnavdev11/stocklens-news`, is private, is writable with this token, and has a `main` branch. Then it reads the
   current file there.
5. **Review** the changes: new, changed, removed and unchanged items, and possible duplicates.
   * Changed items, removed items, duplicates and a file on GitHub that isn't valid each need their own tick.
   * An export older than the one already on GitHub is refused (**replay**), and so is the identical one.
6. Tick the final confirmation and click **Publish to Website**. This makes one commit, then reads the file back and
   compares it byte for byte. The token is then forgotten.

The website shows nothing until its own build has checked the signature and the publication number, as described in
[REPLAY_PROTECTION.md](REPLAY_PROTECTION.md). That build step and the display gate are later production steps that need
your approval.

## The token

* It is kept in one variable in the page's memory and sent only in the `Authorization` header to `api.github.com`.
* It is never put in storage, cookies, the vault, a file, the address bar or the page.
* It is forgotten after every publish attempt (successful or not), after 5 minutes without activity, when another export
  is loaded, when the repository check fails, on **Forget the token**, and when the page closes.
* Only fine-grained `github_pat_` tokens are accepted. Classic `ghp_` tokens and app tokens are refused before anything is
  sent.

## Building and checking (developers)

```
node news_admin_web/build.js && node news_publisher_web/build.js
node news_publisher_web/build.js --check
node tests/test_news_publisher_web.js                    # also with NA_HTML=... or NP_HTML=... to test the built pages
python3 -m unittest test_news_publication test_news_admin_web
python3 news_publisher_web/dev/browser_check.py --report report.json  # headless Chrome, fake GitHub, no real token
```

`node news_publisher_web/build.js --pin-key <public_key>` builds `StockLensNewsPublisher-pinned.html`. That version accepts
exports signed by your key only.
