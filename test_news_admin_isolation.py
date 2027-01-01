"""
Offline tests: the news_admin package stays private.

  * the phase 1 core modules open no network connection, start no process and write no file (checked on the source);
  * the phase 2 app modules may use only what they need: the local web server (http.server, socket for SO_EXCLUSIVEADDRUSE),
    SQLite in memory, the `cryptography` package (vault only), webbrowser and ctypes (launcher only); none of them may import
    an HTTP or network client (urllib.request, http.client, requests, ...), and only vault.py, store.py and the launcher write files;
  * the core depends on nothing outside the Python standard library;
  * the site build never copies the admin package or its fixtures (the website workflow and the page do not reference them);
  * no admin data file is tracked in out/ (the folder the site build copies).
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(ROOT, "news_admin")
CORE = {"__init__.py", "categories.py", "duplicates.py", "growth_events.py", "parsing.py", "process.py", "rights.py", "schema.py", "symbols.py", "text.py", "xlsx.py"}
APP = {"vault.py", "store.py", "web.py", "pages.py", "__main__.py"}
BUILD = {"publication.py"}                       # website-side check of signed publications (development prototype, not wired)
APP_ALLOWED = {
    "vault.py": {"cryptography"},
    "store.py": {"sqlite3"},
    "web.py": {"http.server", "http", "socket"},
    "pages.py": set(),
    "__main__.py": {"webbrowser", "ctypes"},
}
WRITERS = {"vault.py", "__main__.py"}           # store.py and web.py write only through vault.atomic_write
NEVER = {"urllib.request", "http.client", "requests", "urllib3", "ftplib", "smtplib", "subprocess", "telnetlib", "xmlrpc", "imaplib",
         "poplib", "asyncio", "multiprocessing", "pickle", "marshal"}
FORBIDDEN_IMPORTS = {"socket", "ssl", "http", "urllib.request", "urllib3", "requests", "websockets", "ftplib", "smtplib", "subprocess",
                     "shutil", "tempfile", "sqlite3", "pickle", "marshal", "ctypes", "multiprocessing", "asyncio", "webbrowser", "openpyxl"}


def sources(only=None):
    for name in sorted(os.listdir(PKG)):
        if name.endswith(".py") and (only is None or name in only):
            with open(os.path.join(PKG, name), encoding="utf-8") as f:
                yield name, f.read()


class IsolationTests(unittest.TestCase):
    def test_the_package_has_the_expected_modules(self):
        names = {n for n, _ in sources()}
        self.assertEqual(names, CORE | APP | BUILD)

    def test_the_publication_checker_uses_the_standard_library_only_and_opens_no_connection(self):
        for name, src in sources(BUILD):
            for node in ast.walk(ast.parse(src)):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mods = [node.module or ""]
                for m in mods:
                    with self.subTest(module=name, imports=m):
                        top = m.split(".")[0]
                        self.assertIn(top, {"argparse", "base64", "binascii", "datetime", "hashlib", "json", "os", "re", "sys"}, m)

    def test_app_modules_import_nothing_beyond_their_allowance(self):
        for name, src in sources(APP):
            for node in ast.walk(ast.parse(src)):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mods = [node.module or ""]
                for m in mods:
                    with self.subTest(module=name, imports=m):
                        self.assertFalse(any(m == f or m.startswith(f + ".") for f in NEVER), m)
                        risky = any(m == f or m.startswith(f + ".") for f in FORBIDDEN_IMPORTS)
                        if risky:
                            self.assertTrue(any(m == a or m.startswith(a + ".") for a in APP_ALLOWED[name]), "%s may not import %s" % (name, m))

    def test_only_the_vault_and_launcher_open_files_for_writing(self):
        for name, src in sources(APP - WRITERS):
            with self.subTest(module=name):
                for node in ast.walk(ast.parse(src)):
                    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "open":
                        mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
                        self.assertTrue(mode is None or (isinstance(mode, ast.Constant) and set(str(mode.value)) <= set("rbt")))

    def test_the_server_binds_loopback_only(self):
        with open(os.path.join(PKG, "web.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('HOST = "127.0.0.1"', src)
        self.assertNotIn("0.0.0.0", src)
        self.assertIn("SO_EXCLUSIVEADDRUSE", src)

    def test_no_network_process_or_storage_modules_are_imported(self):
        for name, src in sources(CORE):
            tree = ast.parse(src)
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mods = [node.module or ""]
                for m in mods:
                    with self.subTest(module=name, imports=m):
                        self.assertFalse(any(m == f or m.startswith(f + ".") for f in FORBIDDEN_IMPORTS), m)

    def test_only_standard_library_imports(self):
        stdlib = set(getattr(sys, "stdlib_module_names", ()))
        if not stdlib:
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
        for name, src in sources(CORE | APP - {"vault.py"}):
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Import):
                    tops = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    tops = [(node.module or "").split(".")[0]]
                else:
                    continue
                for t in tops:
                    with self.subTest(module=name, imports=t):
                        self.assertIn(t, stdlib)

    def test_no_file_is_written_or_removed(self):
        for name, src in sources(CORE):
            with self.subTest(module=name):
                for node in ast.walk(ast.parse(src)):
                    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "open":
                        mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
                        self.assertTrue(mode is None or (isinstance(mode, ast.Constant) and set(str(mode.value)) <= set("rbt")),
                                        "open() for writing in %s" % name)
                self.assertNotRegex(src, r"\bos\.(remove|unlink|rename|replace|makedirs|mkdir|rmdir|system|popen)\b")
                self.assertNotRegex(src, r"\.write_(text|bytes)\(")

    def test_no_evaluation_of_input(self):
        for name, src in sources():
            with self.subTest(module=name):
                self.assertNotRegex(src, r"(?<![\w.])(eval|exec|compile)\(")
                self.assertNotRegex(src, r"\bos\.(system|popen|startfile)\b")

    def test_the_site_build_never_copies_the_admin_package(self):
        with open(os.path.join(ROOT, ".github", "workflows", "update.yml"), encoding="utf-8") as f:
            wf = f.read()
        self.assertNotIn("news_admin", wf)
        self.assertNotIn("StockLensNewsAdmin", wf)
        # the build copies explicit files only; a wholesale copy of the repository would publish the admin code
        self.assertNotRegex(wf, r"cp\s+-r\s+\.\s+_site|cp\s+-r\s+\*\s+_site|rsync[^\n]*\s\.\s+_site")

    def test_the_page_does_not_reference_the_admin(self):
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("news_admin", page)
        self.assertNotIn("127.0.0.1:8770", page)

    def test_no_admin_data_in_the_published_folder(self):
        out = os.path.join(ROOT, "out")
        names = []
        for base, _, files in os.walk(out):
            names += [os.path.relpath(os.path.join(base, f), out) for f in files]
        for n in names:
            with self.subTest(file=n):
                self.assertFalse(re.search(r"(?i)news_admin|\.sqlite$|pending|rejected", n))

    def test_fixtures_live_under_tests_only(self):
        self.assertTrue(os.path.isdir(os.path.join(ROOT, "tests", "fixtures", "news_admin")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "out", "news")))


if __name__ == "__main__":
    unittest.main()
