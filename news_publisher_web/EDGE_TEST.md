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

## Results: run by the owner on 12 December 2026 (Windows, Edge; version not recorded)

These are the owner's own Edge runs, recorded from the owner's reports. Only E1 and E2 have screenshots in the record. The
full guide and record are kept outside the repository. The guide replaced step 4 of the dry run above (a fake token sent
to the real GitHub) with Edge's DevTools **Offline** setting, and the fake-token test against the real GitHub (E13) was
skipped by the owner.

| Test | Result |
|---|---|
| E1 checksums of both pages | PASS |
| E2 News Admin opens with no network | PASS |
| E3 vault, item, key, signed export | PASS |
| E4 private fields excluded from the export | PASS |
| E5 lock and unlock (the export-number and reopen parts were not run in Edge) | PASS, partial |
| E6 News Admin storage empty | PASS |
| E7 Publisher checks the export; key id matches | PASS |
| E8 tampered export refused | PASS |
| E9 classic token refused | PASS |
| **E10 network failure** | **Application behaviour: PASS.** Observed only: the error was shown, no token was held, and the GET failed with `net::ERR_INTERNET_DISCONNECTED`. **Test isolation: FAIL.** An unauthenticated CORS `OPTIONS` preflight to `api.github.com/repos/Arnavdev11/stocklens-news` reached `20.207.73.85:443` (204). It carried no `Authorization` value, and nothing was written |
| E11 CSP, News Admin | INCONCLUSIVE (Offline mode was on); Publisher half not run |
| E12 Publisher storage empty (5 checks) | PASS |
| E13 fake token against the real GitHub | SKIPPED |
| E14 clean-up | DEFERRED |

**Lesson for future runs:** DevTools "Offline" does not stop CORS preflights. Don't use it as an isolation method.
