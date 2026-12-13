"""
Start the News Admin:  py -m news_admin   (the desktop shortcut runs this with pythonw, so no console window opens)

  --data-dir PATH   private data folder (default: %USERPROFILE%\\StockLensNewsAdmin)
  --port N          local port (default 8770); the server always listens on 127.0.0.1 only
  --no-browser      do not open the browser

On the first run the browser opens the one-time setup link (it carries a random token) to create the admin password.
After that it opens the log-in page. "Close app" in the panel locks the database and stops the server.
"""
import argparse
import datetime as dt
import os
import sys
import threading
import webbrowser

MIN_PYTHON = (3, 12)          # the same minimum as install.ps1 and README.md


def default_data_dir():
    base = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(base, "StockLensNewsAdmin")


def note(data_dir, text):
    """Start-up problems go to launcher.log (no private data is ever written there) and, on Windows, a message box."""
    try:
        os.makedirs(data_dir, exist_ok=True)
        with open(os.path.join(data_dir, "launcher.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (dt.datetime.now().replace(microsecond=0).isoformat(), text))
    except OSError:
        pass
    if sys.stderr:
        try:
            print(text, file=sys.stderr)
        except Exception:
            pass
    if os.name == "nt" and (sys.stderr is None or os.path.basename(sys.executable).lower().startswith("pythonw")):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "StockLens News Admin", 0x10)
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="news_admin", description="StockLens News Admin (local, private)")
    ap.add_argument("--data-dir", default=default_data_dir())
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    if sys.version_info < MIN_PYTHON:
        note(args.data_dir, "Python %d.%d or newer is needed." % MIN_PYTHON)
        return 2
    from . import vault
    from .web import App, LocalServer, HOST
    try:
        vault.require_crypto()
    except vault.VaultError as e:
        note(args.data_dir, str(e))
        return 2
    if not (1024 <= args.port <= 65535):
        note(args.data_dir, "Choose a port between 1024 and 65535.")
        return 2
    app = App(args.data_dir, port=args.port)
    try:
        server = LocalServer(app, HOST)
    except OSError:
        note(args.data_dir, "Port %d is already in use. If the News Admin is already running, use its open browser tab; "
                            "otherwise close the program using the port, or start with --port." % args.port)
        if not args.no_browser:
            webbrowser.open("http://%s:%d/login" % (HOST, args.port))
        return 1
    app.on_quit = server.shutdown
    url = app.setup_url() or "http://%s:%d/login" % (HOST, app.port)
    if sys.stdout:
        try:
            print("StockLens News Admin running at http://%s:%d (this computer only). Data: %s" % (HOST, app.port, app.data_dir))
            if args.no_browser:
                print("Open: %s" % url)
        except Exception:
            pass
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown_app()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
