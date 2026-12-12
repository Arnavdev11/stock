# StockLens News Admin (offline page): user guide

One file, `StockLensNewsAdmin-Final.html`, opened in Microsoft Edge on your computer. It is version 1.0.1, the version shown in the page's header.

- **No installation.** There is no Python, no server, no background program and no network port.
- **No internet.** The page's own security policy makes the browser block every connection it tries to make.
- **Your data stays in your file.** Everything you keep lives in one encrypted vault file (`.slnvault`) that you save yourself.
- **Nothing is published.** The "Publishing preview" only shows what a later export would contain.

## 1. Before you start (once)

1. **Check the file.** In PowerShell, in the folder that holds it, run:

   ```
   Get-FileHash .\StockLensNewsAdmin-Final.html -Algorithm SHA256
   ```

   The hash must match the one you were given. Check it again whenever you get a new version.
2. **Keep it in a private folder.** Put the page and your vault files in a folder only you can open, for example
   `Documents\NewsAdmin`. Recommended: use a separate standard (non-administrator) Windows account for this work, with
   Edge and no extensions.
3. **Have the stock directory ready.** Keep a copy of the public NSE symbol list, `stock_directory.json`. You load it once
   into the vault (section 3).

## 2. Open the page and create a vault

1. Right-click `StockLensNewsAdmin-Final.html`, then **Open with → Microsoft Edge**.
2. Under **Create a new vault**, type the admin password twice. It needs at least 12 characters; a phrase of 5–6 random words
   is best. **It cannot be recovered.**
3. If Edge offers to save the password, choose **Never**. Keep the password in a password manager you trust instead.

![Start screen](docs/01-start.png)

## 3. Load the stock directory

**Settings → Stock directory → choose `stock_directory.json` → Load.** NSE symbols are verified against this list. A
company name on its own never counts as verified; you pick the company from at most 3 candidates.

## 4. Save the vault (do this often)

- **Save vault** (top right) downloads an encrypted file named `news-admin-YYYYMMDD-HHMM.slnvault`.
- Move it into your private folder. The newest file is your data; keep a few older ones, and a copy on a USB drive, as
  backups.
- Closing the tab discards anything not saved. The yellow **Unsaved changes** badge tells you when to save.

![Settings and saving](docs/06-settings.png)

## 5. Import a saved NSE or BSE feed

**Save the feed yourself, in your own browser:**
- **NSE:** open the official *Announcements* RSS feed listed on NSE's RSS page, or the corporate announcements page, and
  press **Ctrl+S**. For the announcements page, choose "Webpage, Complete" or "Webpage, HTML only", whichever keeps the table.
- **BSE:** open the corporate announcements page (or a BSE RSS feed if it opens for you) and press **Ctrl+S**.

**Then, in the News Admin:**
1. Open **Import saved feed**.
2. Choose the exchange the file came from, choose the file, and click **Read the file**.
3. Check the preview:
   - each row shows the exchange, publication time (IST), symbol (✓ = verified), company, subject, link and rights status;
   - rows that are already in your vault are greyed out;
   - untick any row you don't want.
4. Click **Add the ticked announcements to Pending**.

![Import preview](docs/02-import-preview.png)

What happens on import:

| Rule | Detail |
|---|---|
| State | Always **Pending**; never approved or published |
| Rights | **Review** by default; **Blocked** when something needed is missing (for example no link in the feed) |
| Symbol | From the feed or table when present, verified against the stock directory; otherwise candidates from the company name. BSE scrip codes are not NSE symbols, so you pick the company |
| Date | Converted to IST; a date without a time is shown as a date only |
| Text kept | The exchange's subject (up to 200 characters) and short details (up to 1,000). Never the full filing |
| Duplicates | Same link, or same symbol and headline within 3 days, against everything already in the vault. Re-importing the same file adds nothing |
| Refused files | Over 5 MB or 500 announcements, binary, ZIP or Office files, XML with DOCTYPE or ENTITY declarations, files that are not a feed or page, and a file from the other exchange than the one chosen |
| Not trusted | Scripts, images, frames and styles inside a saved page are ignored and never run. Only https links to the exchanges' own sites (nseindia.com/.in, bseindia.com) are kept; any other link, or one with a user name or port, is dropped |

## 6. Review and decide

1. Open an item from **Pending**.
2. Write your own headline and summary (at most 2 lines), tick the categories, pick the company if asked, and add the
   original link if the feed had none.
3. Click **Save and re-check**.
4. Read the right-hand panels:
   - **Fix before approval** (red) blocks the Approve button.
   - **Rights:** Review items need **"I have reviewed the rights for this item"** ticked before Approve works.
   - **Possible duplicates** and **Notes** are warnings; they don't block approval.
5. **Approve**, or **Reject** with a private reason. Rejected items can be restored. Saving an approved item sends it back to
   Pending.

![Item review](docs/04-item.png)

Other decisions:
- **Reject** needs a private reason. Rejected items are listed under **Rejected**, and **Restore to pending** brings one back.
- **Move back to pending** withdraws an approval.
- **Activity** lists every action with its time (added, edited, approved, rejected, restored, unapproved). It never records
  your notes or reasons.
- **Add one item** enters a single announcement or headline by hand. All four kinds are supported: NSE/BSE announcement,
  company press release, official press release and media news.

![Activity](docs/09-activity.png)

![Pending list](docs/03-pending.png)

## 7. Publishing (version 1.1.0, development)

The **Publishing** tab lists what is ready: approved items, as public fields only. Your notes, source text and rights reviews
never appear.

- **Create the publishing key** (once), then **Save vault**. The private key stays inside the encrypted vault. It can only
  sign while the vault is open, and it can't be copied out.
- **Export for publishing** downloads one signed file holding every item that is ready.
- This page still never connects to the internet. Sending the file to GitHub is done with the separate Publisher page; see
  `news_publisher_web/README.md`.

![Publishing](../news_publisher_web/docs/10-admin-publishing.png)

## 8. Lock and reopen

- **Lock locks the page.** Use **Lock**, or wait 15 minutes without activity. The work in memory, including unsaved
  changes, is encrypted until you enter the password again.
- **To continue another day:** open the page, then use **Open a vault file** with your newest `.slnvault` and its password.

![Locked](docs/07-locked.png)

## 9. Change the password

**Settings → Change the password**, then **Save vault**. Vault files saved before the change still open with the old
password.

## 10. Good practice

- **Save often** and keep the newest vault file plus a few older ones.
- **Use a strong passphrase** and keep it in a password manager.
- **Use a separate account or profile:** a separate Windows account, or at least an Edge profile with no extensions.
- **Check the page's SHA-256** before using a new copy.
- **Don't add the page to a website or a synced folder** you share with others.
