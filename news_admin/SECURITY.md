# News Admin: security design and threat model (phase 2)

Scope: the local Windows app in `news_admin/`. It keeps private news work (pending and rejected items, pasted source text,
notes, rejection reasons, rights reviews) on one computer, and it publishes nothing.

## What is protected

| Asset | Where it lives |
|---|---|
| Pending and rejected items, pasted source text (max 1,000 characters), private notes, rejection reasons, rights reviews, the activity log | Encrypted database `news.db.enc`; plaintext only in the app's memory while unlocked |
| Admin password | Never stored. Only a scrypt-derived key wraps the data key |
| Backups | Encrypted `.slnbackup` files in the same format |
| What could become public | Only the 13 public fields of approved items, previewed on the Publishing queue page and never exported in phase 2 |

## Controls

**Encryption at rest**
- The SQLite database is held in memory. On every change it is serialised, compressed, encrypted with **AES-256-GCM**
  under a random 256-bit data key, and written atomically. The previous file is kept as `.prev`.
- The written file is read back and decrypted to prove it opens.
- The data key is wrapped with a key derived from the admin password by **scrypt** (N=2^15, r=8, p=1, 16-byte random salt).
- The file header (format, version, kind, time, scrypt settings, wrapped key) is bound to the ciphertext as authenticated data.
  Any changed byte, or a database file presented as a backup, fails to open.
- A wrong password and a damaged file give the same error.
- Nonces are random and fresh on every write.
- Encryption uses the `cryptography` package, the only dependency outside the Python standard library.

**Local only**
- The server binds to `127.0.0.1` only. Any other address is refused in code and by test.
- On Windows the port is opened with `SO_EXCLUSIVEADDRUSE`, so no other program can bind the same port to impersonate the app.
- The app opens no outbound connection. Tests check this two ways:
  - an import allow-list per module bans HTTP clients, `subprocess` and similar;
  - a run-time test records every socket connect and DNS lookup during a full session; only loopback appears.

**Access control**
- First-run setup needs a one-time random token that only the launcher knows; it puts the token in the URL it opens.
- Every other page needs a session:
  - one admin, one session;
  - the token is 256-bit random;
  - the cookie is `HttpOnly`, `SameSite=Strict` and `Path=/`.
- Sessions end after 15 minutes idle or 8 hours in total, on log-out, and on Close app. Ending a session re-encrypts the
  database, closes it and drops the key.
- After 5 failed log-ins, log-in is refused for 30 s, doubling per further failure up to 15 minutes. scrypt also makes every
  guess slow.

**Web hardening**
- Requests:
  - Host must be `127.0.0.1:<port>` or `localhost:<port>`, otherwise 421. This blocks DNS-rebinding pages.
  - Every POST needs the per-session CSRF token. A cross-site `Origin` (including `null`) or `Sec-Fetch-Site: cross-site`
    is refused.
  - Bodies are limited to 3 MB; chunked bodies are refused.
  - Only GET, HEAD and POST are accepted.
- Responses:
  - `Content-Security-Policy` allows no scripts at all; the UI has no JavaScript.
  - Also sent: `X-Frame-Options: DENY`, `Cache-Control: no-store` (the browser doesn't cache private pages to disk),
    `Referrer-Policy: same-origin`, `nosniff`, COOP and CORP.
- All output is HTML-escaped.
- Request logging is switched off, so query strings, form fields and bodies are never logged.

**Input handling**
- Uploads are limited to 2 MB and 500 rows.
- The `.xlsx` reader is the project's own standard-library reader:
  - formulas are kept as text and never evaluated;
  - a DOCTYPE or ENTITY declaration is refused;
  - an archive that expands too far is refused;
  - worksheet paths outside the workbook are refused.
- Pastes over 1,000 characters per item are refused.

**Private never becomes public**
- `schema.public_record()` is the only path from an item to a public record. It copies exactly the 13 `PUBLIC_FIELDS`.
- `validate_public()` refuses any other field, including every name in `PRIVATE_ONLY`.
- The queue includes only items that are approved and pass `publish_problems()`:
  - no blocking problem;
  - rights not Blocked;
  - Review items carry the owner's rights tick;
  - corporate announcements have a verified symbol;
  - the public record validates.
- Editing an approved item returns it to Pending and clears the rights tick.

**Durability, backup and restore**
- Writes are atomic (temp file, fsync, rename). If the main file is missing, the previous one is used.
- Backups are encrypted and open only with the password in use when they were made.
- Restore checks the backup's password, its authentication tag, the SQLite integrity check and every item's structure before
  replacing anything. It first saves the current data as a backup.
- Backup names are restricted to a fixed pattern, so a download path cannot escape the folder or inject headers.

**Data folder permissions**
- The installer removes inherited permissions from `%USERPROFILE%\StockLensNewsAdmin` and grants access only to the
  installing user and SYSTEM. It then reads the folder's permissions back and checks them. If they cannot be applied or
  verified, installation stops before the app is installed.

**No publishing**
- Phase 2 has no export, no Git, no credentials and no network code.
- `store.mark_published()` exists for phase 3. It refuses anything outside the queue, and nothing calls it.

## Threats considered

| Threat | Result |
|---|---|
| Another computer on the network | Cannot connect: the app listens on 127.0.0.1 only |
| A website open in the browser that tries to reach the app (CSRF, DNS rebinding, framing) | Refused: Host check, CSRF token, Origin and Sec-Fetch-Site checks, SameSite=Strict, frame-ancestors none |
| Another local program that claims first-run setup | Needs the one-time setup token |
| Another Windows user on the same PC | Can't read the data folder (permissions), and the database is encrypted anyway |
| Theft of the disk, laptop or a backup copy | Encrypted. Safety depends on the password's strength; scrypt slows guessing |
| Password guessing through the login page | Lockout with doubling waits, plus scrypt cost per guess |
| Tampered database or backup file | Detected by AES-GCM; refused without changes |
| Malicious spreadsheet (formulas, XML entities, zip bomb) | Formulas are text; DTD/entities refused; size and expansion limits |
| Script injection through pasted text | Everything is escaped; the CSP forbids scripts |
| Private text leaking into the public file | Only `public_record()` builds records; the validator refuses private and unknown fields; tested |
| Unreviewed item being published | Approval needs no blocking problems and the rights tick for Review items; nothing publishes in phase 2 |

## Remaining risks

1. **Malware running as your Windows user** can:
   - read the app's memory while it is unlocked;
   - record keystrokes, including the password;
   - read the browser's pages.

   Encryption at rest can't stop this. Keep Windows updated and use antivirus.
2. **Forgotten password = lost data.** There is no recovery by design.
3. **Weak password.** The minimum is 12 characters with some variety. A short common phrase can still be guessed offline from a
   stolen backup. Use a long, unique passphrase.
4. **Session cookie seen by other local web servers.** Browsers send cookies to every port on `127.0.0.1`, so another local web
   app you visit could receive the session cookie and replay it. Mitigations:
   - the 15-minute idle limit;
   - log-out ends the session;
   - a single session only.

   Log out when you finish, and don't run unknown local web servers.
5. **Plain HTTP on loopback.** Traffic never leaves the computer, but a privileged local process could read it. Same class as
   risk 1.
6. **Python memory.** Decrypted text and the key may stay in memory until Python frees it. Closing the app ends the process.
7. **Browser features.** A browser extension with access to all sites can read the pages. Autofill may offer to save the
   password: use a password manager, or decline.
8. **The installer's one download** comes from PyPI: `cryptography` 51.0.1 and its dependencies `cffi` 2.1.1 and
   `pycparser` 3.12. Exact versions, binary wheels only, and every file must match a SHA-256 hash in `requirements.txt`
   (`pip --require-hashes`); the hashes were checked against PyPI's published metadata on 12 Dec 2026. What remains is trust
   in the cryptography project's own release (the Python Cryptographic Authority) and in pip.
9. **Not yet tested on a real Windows machine.** The installer script and the Windows-only parts haven't been run on Windows:
   `SO_EXCLUSIVEADDRUSE`, `icacls`, the shortcut and the `pythonw` message box. The rest is tested on Linux with Python 3.12 and 3.13
   (the core library also on 3.11).
10. **Clock.** Times use the computer clock (shown as IST). A wrong system clock gives wrong added and approved times.
