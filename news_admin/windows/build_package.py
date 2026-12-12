"""
Build the Windows package of the News Admin: one .zip to unzip on the Windows computer.

  python news_admin/windows/build_package.py --out dist/StockLensNewsAdmin-windows.zip [--directory stock_directory.json]

Layout inside the zip (folder StockLensNewsAdmin/):
  Install News Admin.cmd, Uninstall News Admin.cmd, install.ps1, uninstall.ps1, requirements.txt
  README.md, SECURITY.md
  stock_directory.json          (only when --directory is given: the public NSE symbol list)
  app/news_admin/*.py, app/news_admin/public_item.schema.json

Nothing private goes in: the package holds code, documentation and the public directory only.
"""
import argparse
import json
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
TOP = "StockLensNewsAdmin"


def build(out, directory=None):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("Install News Admin.cmd", "Uninstall News Admin.cmd", "install.ps1", "uninstall.ps1", "requirements.txt"):
            z.write(os.path.join(HERE, name), "%s/%s" % (TOP, name))
        for name in ("README.md", "SECURITY.md"):
            z.write(os.path.join(PKG, name), "%s/%s" % (TOP, name))
        for name in sorted(os.listdir(PKG)):
            if name.endswith(".py") or name == "public_item.schema.json":
                z.write(os.path.join(PKG, name), "%s/app/news_admin/%s" % (TOP, name))
        if directory:
            with open(directory, encoding="utf-8") as f:
                doc = json.load(f)
            if doc.get("kind") != "stock_directory":
                raise SystemExit("not a stock_directory.json")
            z.writestr("%s/stock_directory.json" % TOP, json.dumps(doc))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--directory")
    a = ap.parse_args()
    print(build(a.out, a.directory))
