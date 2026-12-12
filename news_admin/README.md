# StockLens News Admin (Windows, local, private)

A private app for your own Windows computer. You paste or upload NSE/BSE announcements and other headlines, write your own
summary, check the rights, and approve or reject each item. **Phase 2: nothing is published from this app.** The
Publishing queue only previews what a later export would contain.

- Runs only on your computer at `http://127.0.0.1:8770`. No other computer can reach it.
- The app makes no internet connection. The installer downloads one free package (`cryptography`) once, from PyPI.
- The database is encrypted with your admin password. Nothing unencrypted is written to disk.

## 1. Install (once)

1. Install **64-bit Python 3.12 or newer** from <https://www.python.org/downloads/windows/>. It is free. Keep the
   "py launcher" option ticked during installation. (The installer refuses older or 32-bit Python.)
2. Unzip `StockLensNewsAdmin-windows.zip` anywhere, for example in Downloads.
3. Open the unzipped `StockLensNewsAdmin` folder and double-click **Install News Admin.cmd**.
   - If Windows SmartScreen asks, choose **More info → Run anyway**. The script is plain text; you can open
     `install.ps1` in Notepad and read it first.
   - The installer, in this order, stopping at the first failure:
     - checks for 64-bit Python 3.12 or newer;
     - creates your private data folder `%USERPROFILE%\StockLensNewsAdmin` and restricts it to your Windows account (and SYSTEM).
       If that restriction cannot be applied and verified, **installation stops** before anything is installed;
     - copies the app to `%LOCALAPPDATA%\StockLensNewsAdmin\app`;
     - installs `cryptography` 51.0.1 (and its two dependencies) into the app's own Python environment. Exact versions,
       binary wheels only, each file checked against the SHA-256 hashes published on PyPI;
     - adds a **StockLens News Admin** shortcut to the desktop and the Start menu.
4. Running the installer again replaces only the app code folder. Your data folder, database and backups are never deleted
   or changed, and an existing `stock_directory.json` is kept.

## 2. First start: create the admin password

1. Double-click **StockLens News Admin** on the desktop. No window opens; your browser opens the setup page.
2. Choose the admin password: at least 12 characters. A short sentence is good.
   - The password encrypts the database. **It cannot be recovered.** Keep it in a password manager.
   - The setup page works only from the link the app opens, which carries a one-time code. No other program can set the
     password first.
3. You land on **Settings**. If the stock directory says "not loaded", load `stock_directory.json` there (see section 7).

## 3. Log in, log out and close

- Open the app from the desktop shortcut. If it is already running, open <http://127.0.0.1:8770> in your browser.
- Enter the admin password. The database stays encrypted until you log in.
- **Log out** locks the database again. The app also locks it:
  - after 15 minutes without activity;
  - after 8 hours in total.
- **Close app** locks the database and stops the app.
- After 5 wrong passwords, log-in is refused for 30 seconds. The wait doubles with each further mistake, up to 15 minutes.

## 4. Daily use

1. **Add news**:
   - Paste rows from the NSE announcements table, BSE announcement blocks or spreadsheet rows.
   - Or upload a CSV/Excel file. Download the CSV template from the Add news page.
   - Or fill in the one-item form.
   - Pick the type: NSE/BSE announcement, company press release, official press release, or media/financial news.
   - At most 1,000 characters per item. Paste the facts and the link, never the whole filing or article.
2. Everything starts as **Pending**. Open an item:
   - write your own headline and a summary of at most 2 lines (you can prepare it in ChatGPT or Claude);
   - tick the categories;
   - if asked, pick the company from the candidates;
   - add the original https link;
   - click **Save and re-check**.
3. Read the right-hand panel:
   - **Fix before approval** (red) blocks approval.
   - **Rights**:
     - **Blocked:** fix the item first.
     - **Review:** tick "I have reviewed the rights for this item" before approving.
     - **Clear:** you can approve without the tick.
   - **Possible duplicates** and **Notes** are warnings; they don't block approval.
4. Click **Approve**, or **Reject** with a private reason. Rejected items can be restored. Saving an approved item moves it back
   to Pending.
5. **Publishing queue** shows approved items exactly as a future export would contain them: public fields only. Nothing is
   written or sent.

The two website sections are kept apart throughout:
- **Corporate Announcements:** NSE/BSE announcements and company press releases. A verified NSE symbol is required.
- **Business & Market Headlines:** official press releases and media news. "Market-wide" is allowed.

## 5. Back up

- **Settings → Create a backup now** writes an encrypted `.slnbackup` file to `%USERPROFILE%\StockLensNewsAdmin\backups`.
  You can also download any backup from that list.
- Copy backups to a USB drive or another disk now and then. They are encrypted, so a copy outside the computer is safe as
  long as the password is safe.
- A backup opens only with the admin password that was in use when it was made.

## 6. Restore

1. **Settings → Restore a backup**: choose the `.slnbackup` file and type **that backup's** password.
2. The app first saves the current data as a new backup, so a restore can always be undone.
3. A wrong password or a damaged or altered file is refused, and nothing changes.
4. After a restore, the admin password is the backup's password.

To move to a new computer: install the app, finish setup with any password, then restore your latest backup with its own
password.

## 7. The stock directory

NSE symbols are verified against `stock_directory.json`, the public list of NSE symbols that GetStockLens already
publishes. The package includes a copy.

To load a newer copy:
1. Download <https://raw.githubusercontent.com/Arnavdev11/stock/stocklens-data/stock_directory.json> in your browser.
2. Load it in **Settings → Stock directory**.

## 8. Change the password

**Settings → Change the admin password.** Backups made before the change keep the old password.

## 9. Uninstall

Double-click **Uninstall News Admin.cmd**. It removes the app and its shortcuts. Your data folder
`%USERPROFILE%\StockLensNewsAdmin` is kept; delete it yourself only if you no longer need the data and backups.

## 10. Files

| Where | What |
|---|---|
| `%LOCALAPPDATA%\StockLensNewsAdmin\app` | the app code (replaced on update) |
| `%LOCALAPPDATA%\StockLensNewsAdmin\venv` | the app's own Python environment |
| `%USERPROFILE%\StockLensNewsAdmin\news.db.enc` | the encrypted database (`.prev` is the version before the last save) |
| `%USERPROFILE%\StockLensNewsAdmin\backups\` | encrypted backups |
| `%USERPROFILE%\StockLensNewsAdmin\stock_directory.json` | public NSE symbol list |
| `%USERPROFILE%\StockLensNewsAdmin\launcher.log` | start-up problems only (never news text) |

## 11. Troubleshooting

- **"Port 8770 is already in use"**: the app is probably already running. Use its browser tab or open
  <http://127.0.0.1:8770>. Otherwise, sign out of Windows and in again.
- **Nothing happens when the shortcut is clicked**: read `launcher.log` in the data folder, or run the installer again.
- **"Form expired"**: the session ended. Reload the page and log in again.
- **Forgotten password**: there is no recovery. Restore a backup whose password you remember, or start again by deleting
  `news.db.enc` and `news.db.enc.prev`. Deleting those files destroys the data in them.
