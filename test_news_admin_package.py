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

    def test_dependencies_are_pinned_and_hash_checked(self):
        text = read("requirements.txt")
        body = re.sub(r"\\\r?\n\s*", " ", "\n".join(l for l in text.splitlines() if not l.startswith("#")))
        reqs = [l.split() for l in body.splitlines() if l.strip()]
        self.assertEqual([r[0] for r in reqs], ["cryptography==51.0.1", "cffi==2.1.1", "pycparser==3.12"])
        for r in reqs:
            hashes = [x for x in r[1:] if x.startswith("--hash=")]
            self.assertEqual(len(hashes), len(r) - 1)
            self.assertTrue(hashes)
            for x in hashes:
                self.assertRegex(x, r"^--hash=sha256:[0-9a-f]{64}$")
        self.assertIn("4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854", text)   # cryptography cp311-abi3 win_amd64

    def test_python_minimum_is_the_same_everywhere(self):
        ps = read("install.ps1")
        self.assertIn("$MinMajor = 3", ps)
        self.assertIn("$MinMinor = 12", ps)
        with open(os.path.join(ROOT, "news_admin", "__main__.py"), encoding="utf-8") as f:
            self.assertIn("MIN_PYTHON = (3, 12)", f.read())
        with open(os.path.join(ROOT, "news_admin", "README.md"), encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("64-bit Python 3.12 or newer", readme)
        self.assertNotRegex(readme, r"3\.11")

    def test_installer(self):
        ps = read("install.ps1")
        self.assertIn("-m pip install", ps)
        self.assertIn("--only-binary=:all:", ps)
        self.assertIn("--require-hashes", ps)
        self.assertIn("struct.calcsize('P') * 8", ps)                         # 64-bit Python only
        self.assertIn("requirements.txt", ps)
        self.assertIn("icacls", ps)
        self.assertIn("/inheritance:r", ps)
        # a failed or unverifiable permission change stops the installer, before the app is copied or anything is installed
        acl = ps.index("& icacls")
        after = ps[acl:ps.index("# ---", acl)]
        self.assertIn('if ($LASTEXITCODE -ne 0) { Fail "Could not restrict access', after)
        self.assertIn("AreAccessRulesProtected", after)
        self.assertIn("if ($others.Count -gt 0) { Fail", after)
        self.assertNotIn("Warning", after)
        self.assertLess(acl, ps.index("Remove-Item"))
        self.assertLess(acl, ps.index("-m venv"))
        self.assertLess(acl, ps.index("pip install"))
        self.assertLess(acl, ps.index("CreateShortcut"))
        self.assertIn("exit 1", ps[ps.index("function Fail"):ps.index("function Fail") + 200])

    def test_installer_removes_only_the_app_code_folder(self):
        ps = read("install.ps1")
        removes = re.findall(r"Remove-Item[^\r\n]*", ps)
        self.assertEqual(removes, ["Remove-Item -Recurse -Force -LiteralPath $Target }"])
        self.assertIn('$Target = Join-Path $AppDir "news_admin"', ps)
        self.assertIn('$AppDir   = Join-Path $Root "app"', ps)
        self.assertIn('$Root     = Join-Path $env:LOCALAPPDATA "StockLensNewsAdmin"', ps)
        for bad in ("Remove-Item -Recurse -Force $DataDir", "Clear-Content", "Set-Content", "Out-File", "Move-Item", "Rename-Item"):
            self.assertNotIn(bad, ps)
        # personal files are never listed or read: the only Get-ChildItem is over the package's own app folder
        self.assertEqual(re.findall(r"Get-ChildItem[^|\r\n]*", ps), ["Get-ChildItem -LiteralPath $Source -File "])
        for bad in ("Get-Content", "Documents", "Downloads", "OneDrive", "Compress-Archive", "Send-MailMessage", "Copy-Item -Path $env"):
            self.assertNotIn(bad, ps)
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
