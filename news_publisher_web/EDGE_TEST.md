# Windows Microsoft Edge checks (to be run by you; not yet run)

These checks have to run on your Windows computer. They have **not** been run: Edge can't be installed in the development
environment. Until every item passes, the Publisher and the 1.1.0 News Admin are not cleared.

Open each page from a local folder, using **File → Open** in Edge. Open DevTools (F12) and go to the **Network** tab, with
**Preserve log** ticked.

## News Admin 1.1.0

1. Create a test vault, and approve one official press release.
2. Go to **Publishing → Create the publishing key**, then **Export for publishing**.
3. **Network tab:** there are no requests apart from the page itself and `blob:` downloads.
4. Run **Lock → Unlock**, and export again: the number is higher.
5. Save the vault, reload the page, open the vault and export again: this works too.
6. In DevTools, open **Application**:
   * Local Storage, Session Storage, IndexedDB and Cookies for the file are all empty;
   * Cache storage is empty.

## Publisher 1.0.0 (dry run, no token)

1. Check the SHA-256 of `StockLensNewsPublisher.html` against SHA256SUMS.txt by running
   `Get-FileHash StockLensNewsPublisher.html` in PowerShell.
2. Choose the export. The key id shown matches the News Admin.
3. Paste `ghp_` followed by 36 letters: the page refuses it, and the **Network tab shows no request**.
4. Paste `github_pat_` followed by about 80 random letters (not a real token) and click **Check the repository**:
   * the only requests are to `api.github.com`;
   * GitHub answers **401** and the page reports "wrong, expired or revoked";
   * the request headers show `Authorization` and **no cookies**.
5. In the Console, run `fetch("https://example.com")`: it is blocked by the Content Security Policy.
6. **Application**: no storage of any kind.

## Publisher with your real token (approval step 4, after the repository exists)

1. Run **one** test publish of test items to `stocklens-news`.
2. Check the commit on GitHub: the file content equals the export file.
3. Publish the same export again: the page says it is already there.
4. Publish an older export: the page refuses it as older.
5. Revoke or keep the token as you prefer.

Record the result (date, Edge version, pass or fail per step) in this file.
