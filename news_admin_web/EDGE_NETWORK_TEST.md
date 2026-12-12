# Offline network test in Microsoft Edge on Windows (manual)

This test must be done by you, on the Windows computer, because it can't be run from the development environment. It shows
that the page makes no network connections in Edge. Takes about 10 minutes.

## Prepare

1. **Check the file.** In PowerShell, in the folder that holds the page, run:

   ```
   Get-FileHash .\StockLensNewsAdmin.html -Algorithm SHA256
   ```

   It must match the SHA-256 you were given.
2. **Open the page.** Open Edge and press **Ctrl+Shift+N** for an InPrivate window: no extensions and no saved data. Then drag
   `StockLensNewsAdmin.html` into the window.
3. **Open the Network panel.** Press **F12**, open the **Network** tab, tick **Preserve log**, and make sure the red record dot
   is on.

## Test 1 - no requests during normal use

1. Create a test vault with any long password.
2. In **Settings**, load `stock_directory.json`.
3. Import each of the four files in the `samples` folder.
4. Open one item, write a summary, tick the rights box, and approve it.
5. Open **Publishing preview**.
6. Click **Save vault**, then **Lock**, then unlock.

**Expected:** the Network list shows only `StockLensNewsAdmin.html` (from `file://`) and the downloaded `blob:` vault.
There must be no `http://` or `https://` request at all.

## Test 2 - the page refuses to connect even when told to

In DevTools, open the **Console** tab, paste each line, and press Enter:

```
fetch('https://www.nseindia.com/').then(() => 'CONNECTED', e => 'blocked: ' + e.message)
```

```
new Promise(r => { const i = new Image(); i.onload = () => r('LOADED'); i.onerror = () => r('blocked'); i.src = 'https://www.bseindia.com/favicon.ico'; })
```

```
new Promise(r => { const w = new WebSocket('wss://example.com/'); w.onopen = () => r('OPEN'); w.onerror = () => r('blocked'); })
```

**Expected:** each result says `blocked`, and the console shows a red message containing
`violates the following Content Security Policy directive`. The Network tab shows no request to those hosts. If it shows one,
it is marked "(blocked:csp)".

## Test 3 - works with the internet switched off

1. Turn on **Airplane mode** in Windows, or disconnect the network.
2. Open the page again, open your test vault, import a sample, and save.

**Expected:** everything works exactly as before.

## Test 4 - Edge settings

Open `edge://extensions`. Check that no extension has **Allow access to file URLs** switched on, or use the InPrivate window,
where extensions are off.

## Record the result

Note the date, the Windows and Edge versions (`edge://version`), and **Pass** or **Fail** for each test. Then delete the test
vault.

Until all four tests pass in your Edge, the page is not cleared for use with real data.
