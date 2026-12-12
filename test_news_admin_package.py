"""
Offline tests: the Windows package of the News Admin (news_admin/windows/).

The installer itself is PowerShell and runs only on Windows; these tests check what can be checked anywhere: the zip holds the
app, the installer and the documentation and nothing private; the installer installs only the pinned package, binds nothing,
restricts the data folder and creates the desktop shortcut; the shortcut starts the app with pythonw.
"""
import os
import re
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
WIN = os.path.join(ROOT, "news_admin", "windows")


def read(name):
    with open(os.path.join(WIN, name), encoding="utf-8", newline="") as f:
        return f.read()


class PackageTests(unittest.TestCase):
    def test_the_zip_holds_app_installer_and_docs_only(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_package", os.path.join(WIN, "build_package.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            out = mod.build(os.path.join(tmp, "pkg.zip"), os.path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json"))
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
        top = "StockLensNewsAdmin/"
        for need in ("Install News Admin.cmd", "Uninstall News Admin.cmd", "install.ps1", "uninstall.ps1", "requirements.txt", "README.md",
                     "SECURITY.md", "stock_directory.json", "app/news_admin/__main__.py", "app/news_admin/web.py", "app/news_admin/vault.py",
                     "app/news_admin/public_item.schema.json"):
            self.assertIn(top + need, names)
        for n in names:
            with self.subTest(file=n):
                self.assertTrue(n.startswith(top))
                self.assertFalse(re.search(r"\.enc$|\.slnbackup$|\.prev$|__pycache__|\.pyc$|test_|fixtures", n))
        py = {n.rsplit("/", 1)[1] for n in names if n.startswith(top + "app/news_admin/") and n.endswith(".py")}
        self.assertEqual(py, {f for f in os.listdir(os.path.join(ROOT, "news_admin")) if f.endswith(".py")})

    def test_one_pinned_free_dependency(self):
        lines = [l.strip() for l in read("requirements.txt").splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^cryptography==\d+\.\d+\.\d+$")

    def test_installer(self):
        ps = read("install.ps1")
        self.assertIn("-m pip install", ps)
        self.assertIn("--only-binary=:all:", ps)
        self.assertIn("requirements.txt", ps)
        self.assertIn("icacls", ps)
        self.assertIn("/inheritance:r", ps)
        self.assertIn('Arguments = "-m news_admin"', ps)
        self.assertIn("pythonw.exe", ps)
        self.assertIn('GetFolderPath("Desktop")', ps)
        self.assertIn(r'Join-Path $env:USERPROFILE "StockLensNewsAdmin"', ps)
        # no other downloads, no admin rights, no scheduled start, no firewall change, nothing sent anywhere
        for bad in ("Invoke-WebRequest", "Invoke-RestMethod", "DownloadFile", "Start-BitsTransfer", "curl ", "wget ", "RunAs",
                    "Register-ScheduledTask", "New-NetFirewallRule", "netsh", "git ", "Set-ExecutionPolicy"):
            self.assertNotIn(bad, ps)
        self.assertTrue(ps.endswith("\r\n"))

    def test_uninstaller_keeps_the_data(self):
        ps = read("uninstall.ps1")
        self.assertIn("Remove-Item -Recurse -Force $Root", ps)
        self.assertNotRegex(ps, r"Remove-Item[^\n]*\$DataDir")

    def test_cmd_wrappers(self):
        for name in ("Install News Admin.cmd", "Uninstall News Admin.cmd"):
            with open(os.path.join(WIN, name), "rb") as f:
                data = f.read()
            self.assertIn(b"\r\n", data)
            self.assertIn(b"-ExecutionPolicy Bypass -File", data)


if __name__ == "__main__":
    unittest.main()
