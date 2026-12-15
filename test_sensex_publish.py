"""Tests for sensex_publish.py - the SENSEX publication guard of the site folder. No network, no token, no real clock. Run: python3 -m unittest test_sensex_publish -v

They check the module on its own AND the real "Build site folder" steps of update.yml and market_data.yml: the run block of each step is executed with bash
on a throw-away copy layout, so what is proved is what the workflow text really does.
"""
import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import sensex_data_updater as sx
import sensex_publish as sp

ROOT = Path(__file__).resolve().parent
WORKFLOWS = ["update.yml", "market_data.yml"]
NOW = dt.datetime(2026, 10, 6, 21, 0, tzinfo=sx.mu.IST)


def candles():
    out, d, i = [], dt.date(2026, 9, 28), 0
    while d <= dt.date(2026, 10, 6):
        if d.weekday() < 5:
            c = 81000.0 + 10 * i
            out.append({"date": d.isoformat(), "open": c, "high": c + 5, "low": c - 5, "close": c, "volume": None})
            i += 1
        d += dt.timedelta(days=1)
    return out


def good_doc(approved=True):
    return sx.build_doc({"instrument_key": "BSE_INDEX|SENSEX", "instrument_name": "SENSEX"}, candles(), NOW, "2026-10-06", approved)


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")


def quiet(fn, *a, **k):
    lines = []
    code = fn(*a, out=lines.append, **k)
    return code, lines



def _without_site_build(text):
    """publish_site_only.yml with its "Build site folder" step removed. That step is byte-identical to update.yml's (test_publish_site_only.py)."""
    i = text.index("      - name: Build site folder\n")
    return text[:i] + text[text.index("\n\n", i):]


class Env(unittest.TestCase):
    def test_default_and_every_non_true_value_is_not_approved(self):
        self.assertIs(sp.PUBLISH_DEFAULT, False)
        self.assertIs(sp.approved({}), False)
        for v in ["", " ", "false", "False", "0", "1", "yes", "on", "truee", "tru", "true false", "t", "null", None, 1, True]:
            self.assertIs(sp.approved({sp.ENV_FLAG: v}), False, repr(v))

    def test_only_the_text_true_approves(self):
        for v in ["true", "TRUE", "True", " true ", "true\n"]:
            self.assertIs(sp.approved({sp.ENV_FLAG: v}), True, repr(v))

    def test_it_reads_the_real_environment_when_none_is_given(self):
        with mock.patch.dict(os.environ, {sp.ENV_FLAG: "true"}):
            self.assertIs(sp.approved(), True)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(sp.ENV_FLAG, None)
            self.assertIs(sp.approved(), False)

    def test_the_constants_agree_with_the_updater(self):
        self.assertEqual(sp.ENV_FLAG, sx.ENV_FLAG)
        self.assertEqual((sp.KIND, sp.SCHEMA_VERSION, sp.KEY, sp.LABEL), (sx.KIND, sx.SCHEMA_VERSION, sx.VERIFIED_KEY, sx.LABEL))
        self.assertEqual(sp.ALLOWED_PATH, Path("out") / sx.OUT_FILE.name)
        self.assertIs(sx.PUBLIC_DISPLAY_DEFAULT, False)


class Site(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.site = Path(self._t.name) / "_site"
        (self.site / "out").mkdir(parents=True)
        self.others = {"index.html": "<html>page</html>", "out/historical.json": '{"benchmark":{"symbol":"NIFTY 50","candles":[1,2,3]}}',
                       "out/scans.json": "{}", "out/index_history.json": '{"kind":"index_history"}', "out/by_symbol/AAA.json": "{}",
                       "out/by_symbol/HDFCSENSEX.json": '{"symbol":"HDFCSENSEX"}', "out/company_profiles.json": "{}"}
        for rel, text in self.others.items():
            write(self.site / rel, text)
        self.sx = self.site / "out" / "sensex_history.json"

    def others_intact(self):
        for rel, text in self.others.items():
            self.assertEqual((self.site / rel).read_text(encoding="utf-8"), text, rel)

    def guard(self, env):
        return quiet(sp.guard, self.site, env)

    def test_no_sensex_file_is_always_fine(self):
        for env in ({}, {sp.ENV_FLAG: "true"}, {sp.ENV_FLAG: "false"}):
            code, lines = self.guard(env)
            self.assertEqual((code, lines), (0, []))
        self.others_intact()

    def test_not_approved_removes_the_file_whatever_it_says(self):
        for env in ({}, {sp.ENV_FLAG: "false"}, {sp.ENV_FLAG: ""}, {sp.ENV_FLAG: "yes"}, {sp.ENV_FLAG: "1"}):
            for doc in (good_doc(True), good_doc(False), "not json at all", {"kind": "x"}):
                write(self.sx, doc)
                code, lines = self.guard(env)
                self.assertEqual(code, 0, (env, lines))
                self.assertFalse(self.sx.exists(), (env, doc if isinstance(doc, str) else list(doc)[:3]))
                self.assertTrue(any("removed" in l for l in lines))
        self.others_intact()

    def test_not_approved_removes_sensex_files_wherever_they_are_and_whatever_they_are_called(self):
        write(self.site / "out" / "by_symbol" / "sensex_history.json", good_doc(True))
        write(self.site / "out" / "sensex_history.json.bak", good_doc(True))
        write(self.site / "SENSEX_History.JSON", good_doc(True))
        write(self.site / "out" / "renamed.dat", good_doc(True))                         # a SENSEX file under an innocent name is found by what it says
        write(self.site / "out" / "again.txt", '{"instrument": {"instrument_key": "BSE_INDEX|SENSEX"}}')
        write(self.site / "deep" / "er" / "sensex.json", "{}")
        link = self.site / "out" / "sensex_link.json"
        link.symlink_to(self.site / "index.html")
        code, lines = self.guard({})
        self.assertEqual(code, 0, lines)
        self.assertEqual(sp.find_sensex_files(self.site), [])
        self.assertTrue((self.site / "index.html").exists(), "a link to another file removes only the link")
        self.others_intact()

    def test_similar_names_of_real_stock_files_are_never_touched(self):
        for rel in ("out/by_symbol/SENSEXETF.json", "out/by_symbol/ABCSENSEX.json"):
            write(self.site / rel, '{"symbol": "X"}')
        self.assertEqual(self.guard({})[0], 0)
        for rel in ("out/by_symbol/HDFCSENSEX.json", "out/by_symbol/SENSEXETF.json", "out/by_symbol/ABCSENSEX.json"):
            self.assertTrue((self.site / rel).exists(), rel)
        self.others_intact()

    def test_approved_keeps_only_a_valid_approved_file_at_the_one_allowed_path(self):
        write(self.sx, good_doc(True))
        before = self.sx.read_bytes()
        code, lines = self.guard({sp.ENV_FLAG: "true"})
        self.assertEqual((code, lines), (0, []))
        self.assertEqual(self.sx.read_bytes(), before)
        self.others_intact()
        self.assertEqual(quiet(sp.check, self.site, {sp.ENV_FLAG: "true"}), (0, []))

    def test_approved_but_the_file_is_not_fit_is_removed_and_fails(self):
        def mutate(f):
            d = good_doc(True)
            f(d)
            return d
        bad = {
            "flag false": good_doc(False),
            "flag missing": mutate(lambda d: d.pop("public_display_approved")),
            "flag is the text true": mutate(lambda d: d.update(public_display_approved="true")),
            "flag is 1": mutate(lambda d: d.update(public_display_approved=1)),
            "wrong kind": mutate(lambda d: d.update(kind="index_history")),
            "wrong schema": mutate(lambda d: d.update(schema_version=2)),
            "wrong key": mutate(lambda d: d["instrument"].update(instrument_key="BSE_INDEX|BSE500")),
            "wrong label": mutate(lambda d: d["instrument"].update(label="NIFTY 50")),
            "no instrument": mutate(lambda d: d.pop("instrument")),
            "one candle": mutate(lambda d: d.update(candles=d["candles"][:1])),
            "no candles": mutate(lambda d: d.pop("candles")),
            "candles not a list": mutate(lambda d: d.update(candles={"a": 1})),
            "descending": mutate(lambda d: d.update(candles=list(reversed(d["candles"])))),
            "duplicate date": mutate(lambda d: d["candles"].append(dict(d["candles"][-1]))),
            "zero close": mutate(lambda d: d["candles"][2].update(close=0)),
            "text close": mutate(lambda d: d["candles"][2].update(close="81000")),
            "bool close": mutate(lambda d: d["candles"][2].update(close=True)),
            "bad date": mutate(lambda d: d["candles"][2].update(date="2026-13-45x")),
            "last_date mismatch": mutate(lambda d: d.update(last_date="2026-09-30")),
            "as_of mismatch": mutate(lambda d: d.update(as_of="2026-09-30")),
            "a list": [1, 2],
            "not json": "{{{",
            "empty": "",
            "json null": "null",
        }
        for name, doc in bad.items():
            write(self.sx, doc)
            code, lines = self.guard({sp.ENV_FLAG: "true"})
            self.assertEqual(code, 1, name)
            self.assertFalse(self.sx.exists(), name + ": the unfit file must be removed")
            self.assertTrue(any("::error::" in l for l in lines), name)
        self.others_intact()

    def test_approved_still_removes_a_second_copy_and_fails(self):
        write(self.sx, good_doc(True))
        write(self.site / "out" / "by_symbol" / "sensex_history.json", good_doc(True))
        code, lines = self.guard({sp.ENV_FLAG: "true"})
        self.assertEqual(code, 1, lines)
        self.assertTrue(self.sx.exists(), "the file at the allowed path was valid and stays")
        self.assertFalse((self.site / "out" / "by_symbol" / "sensex_history.json").exists())
        write(self.site / "sensex_history.json", good_doc(True))                         # the site root is not the allowed path either
        self.assertEqual(self.guard({sp.ENV_FLAG: "true"})[0], 1)
        self.assertFalse((self.site / "sensex_history.json").exists())

    def test_a_symlinked_directory_is_never_followed_and_nothing_outside_the_site_is_touched(self):
        outside = Path(self._t.name) / "outside"                                          # a folder next to the site, reachable only through links
        outside.mkdir()
        inner = outside / "sensex_history.json"
        write(inner, good_doc(True))
        keep = outside / "notes.json"
        write(keep, '{"keep": 1}')
        snapshot = {f.name: f.read_bytes() for f in outside.iterdir()}
        (self.site / "out" / "linked_dir").symlink_to(outside, target_is_directory=True)                 # an ordinary name: the link is left alone
        (self.site / "out" / "sensex_dir").symlink_to(outside, target_is_directory=True)                 # a SENSEX name: only the link itself may go
        self.assertEqual(sp.find_sensex_files(self.site), [self.site / "out" / "sensex_dir"], "the walk does not enter the linked folder")
        for env in ({}, {sp.ENV_FLAG: "false"}, {sp.ENV_FLAG: "true"}):
            code, lines = quiet(sp.guard, self.site, env)
            self.assertEqual(code, 1 if env.get(sp.ENV_FLAG) == "true" else 0, (env, lines))                  # approved: a SENSEX file anywhere but the allowed path fails the step
            self.assertEqual({f.name: f.read_bytes() for f in outside.iterdir()}, snapshot, "nothing outside the site folder was changed")
            self.assertTrue(inner.exists() and keep.exists())
            self.assertTrue((self.site / "out" / "linked_dir").is_symlink(), "a link with an ordinary name stays")
            self.assertFalse((self.site / "out" / "sensex_dir").is_symlink() or (self.site / "out" / "sensex_dir").exists(), "a SENSEX-named link is removed as a link")
            (self.site / "out" / "sensex_dir").symlink_to(outside, target_is_directory=True)
        self.assertEqual(quiet(sp.check, self.site, {})[0], 1, "check sees the SENSEX-named link")
        self.assertEqual({f.name: f.read_bytes() for f in outside.iterdir()}, snapshot)
        # a SENSEX file reachable only through an ordinary-named link is not inspected (documented limit: the build steps create no links)
        (self.site / "out" / "sensex_dir").unlink()
        self.assertEqual(sp.find_sensex_files(self.site), [])

    def test_a_link_at_the_allowed_path_is_not_accepted(self):
        real = self.site / "elsewhere.dat"
        write(real, good_doc(True))
        self.sx.symlink_to(real)
        code, _ = self.guard({sp.ENV_FLAG: "true"})
        self.assertEqual(code, 1)
        self.assertFalse(self.sx.exists() or self.sx.is_symlink())

    def test_check_is_read_only(self):
        write(self.sx, good_doc(True))
        before = self.sx.read_bytes()
        code, lines = quiet(sp.check, self.site, {})
        self.assertEqual(code, 1)
        self.assertTrue(any("sensex_history.json" in l for l in lines))
        self.assertEqual(self.sx.read_bytes(), before, "check never changes anything")
        write(self.sx, good_doc(False))
        self.assertEqual(quiet(sp.check, self.site, {sp.ENV_FLAG: "true"})[0], 1)
        self.sx.unlink()
        self.assertEqual(quiet(sp.check, self.site, {})[0], 0)


class FailSafe(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.site = Path(self._t.name) / "_site"
        (self.site / "out").mkdir(parents=True)
        self.sx = self.site / "out" / "sensex_history.json"
        write(self.sx, good_doc(True))

    def test_a_missing_site_folder_fails_in_both_modes(self):
        gone = Path(self._t.name) / "nope"
        for fn in (sp.guard, sp.check):
            for env in ({}, {sp.ENV_FLAG: "true"}):
                code, lines = quiet(fn, gone, env)
                self.assertEqual(code, 1)
                self.assertTrue(any("does not exist" in l for l in lines))

    def test_a_file_given_as_the_site_fails(self):
        self.assertEqual(quiet(sp.guard, self.sx, {})[0], 1)
        self.assertTrue(self.sx.exists(), "nothing was changed")

    def test_a_folder_that_cannot_be_read_fails_without_deleting_anything(self):
        def boom(*a, **k):
            raise PermissionError("no")
        with mock.patch.object(sp.os, "walk", boom):
            self.assertEqual(quiet(sp.guard, self.site, {})[0], 1)
            self.assertEqual(quiet(sp.check, self.site, {})[0], 1)
        self.assertTrue(self.sx.exists())

    def test_a_file_that_cannot_be_removed_fails(self):
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("no")):
            code, lines = quiet(sp.guard, self.site, {})
        self.assertEqual(code, 1)
        self.assertTrue(any("could not remove" in l for l in lines))
        self.assertTrue(self.sx.exists())

    def test_a_removal_that_silently_did_nothing_is_caught_by_the_recheck(self):
        with mock.patch.object(Path, "unlink", lambda self_, *a, **k: None):
            code, lines = quiet(sp.guard, self.site, {})
        self.assertEqual(code, 1)
        self.assertTrue(any("still in the site folder" in l for l in lines))

    def test_main_rejects_bad_arguments(self):
        for argv in ([], ["guard"], ["guard", "--site"], ["guard", "--site", ""], ["publish", "--site", str(self.site)], ["guard", "_site"],
                     ["guard", "--site", str(self.site), "extra"], ["--site", str(self.site), "guard"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(sp.main(argv), 2, argv)
            self.assertIn("usage", err.getvalue())
        self.assertTrue(self.sx.exists(), "bad arguments never change anything")

    def test_main_runs_the_two_modes(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(sp.ENV_FLAG, None)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sp.main(["check", "--site", str(self.site)]), 1)
                self.assertEqual(sp.main(["guard", "--site", str(self.site)]), 0)
        self.assertFalse(self.sx.exists())

    def test_a_non_utf8_or_huge_unrelated_file_does_not_break_the_scan(self):
        (self.site / "out" / "binary.json").write_bytes(b"\xff\xfe\x00garbage" * 2000)
        self.sx.unlink()
        self.assertEqual(quiet(sp.guard, self.site, {})[0], 0)
        self.assertTrue((self.site / "out" / "binary.json").exists())


def step_of(name):
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    steps = [s for s in wf["jobs"]["build"]["steps"] if s.get("name") == "Build site folder"]
    assert len(steps) == 1
    return steps[0]


# Stage 9D: the daily build (update.yml) removes out/index_history.json from the site folder (Upstox index candles; redistribution rights not yet approved).
# market_data.yml is unchanged and still copies it.
HELD_BACK = {"update.yml": "out/index_history.json"}


class Workflows(unittest.TestCase):
    """The real build steps, run with bash in a throw-away working folder."""

    def lay_out(self, root, with_sensex, flag_doc=True, saved=False):
        (root / "out").mkdir()
        files = {"index.html": "<html>page</html>", "company_profiles.json": '{"profiles":1}', "out/historical.json": '{"benchmark":{"symbol":"NIFTY 50"}}',
                 "out/scans.json": '{"scans":1}', "out/fiidii_history.json": "{}", "out/index_history.json": "{}", "out/by_symbol/AAA.json": '{"a":1}'}
        for rel, text in files.items():
            write(root / rel, text)
        if with_sensex:
            write(root / "out" / "sensex_history.json", good_doc(flag_doc))
        if saved:                                                                          # the file sensex_data.yml saves on the data branch
            write(root / "ledger-branch" / "sensex" / "sensex_history.json", good_doc(flag_doc) if saved is True else saved)
        shutil.copy(ROOT / "sensex_publish.py", root / "sensex_publish.py")
        return files

    def run_step(self, name, root, flag):
        step = step_of(name)
        env = {k: str(v) for k, v in (step.get("env") or {}).items()}
        if flag is not None:
            env[sp.ENV_FLAG] = flag
        script = step["run"].replace("python sensex_publish.py", '"%s" sensex_publish.py' % sys.executable)
        e = dict(os.environ)
        e.pop(sp.ENV_FLAG, None)
        e.update(env)
        return subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=str(root), env=e, capture_output=True, text=True, timeout=120)

    def test_the_daily_build_derives_market_activity_without_credentials_and_without_index_history(self):
        t = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
        i, j, k = t.index("Derive and validate market activity data"), t.index("- name: Build site folder"), t.index("python sensex_publish.py guard")
        self.assertTrue(t.index("- name: Validate outputs") < i < j < k)                   # after the other validation, before the site is built, guard still last
        step = t[i:j]
        self.assertIn("continue-on-error: true", step)                                       # a failure never stops the site from publishing
        self.assertIn("python market_data_updater.py", step)
        self.assertIn("python validate_market_outputs.py", step)
        for banned in ("UPSTOX", "secrets.", "index_data_updater", "curl", "wget"):
            self.assertNotIn(banned, step)                                                   # reads the saved NSE files only; the Upstox index file is never fetched here
        build = t[j:k]
        self.assertIn("rm -f _site/out/index_history.json", build)                          # and an index file from the cache is held back from the site
        self.assertTrue(build.index("cp out/*.json _site/out/") < build.index("rm -f _site/out/index_history.json"))
        self.assertEqual(t.count("python sensex_publish.py guard --site _site"), 1)

    # --- Stage 9D: the generation step's cleanup, and which derived files the daily build may publish
    MARKET_FILES = ["market_breadth.json", "market_movers.json", "market_activity.json", "market_dma.json"]

    def run_market_step(self, upd_rc, val_rc):
        """The real generation step, run with bash -e in a throw-away folder. The two scripts are stand-ins that only exit with the given code."""
        t = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
        script = t[t.index("Derive and validate market activity data"):t.index("- name: Build site folder")].split("run: |\n", 1)[1]
        script = "\n".join(l[10:] if l.startswith(" " * 10) else l for l in script.splitlines() if not l.strip().startswith("#"))
        script = script.replace("python ", '"%s" ' % sys.executable)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "out").mkdir()
            for name in self.MARKET_FILES + ["scans.json", "historical.json", "index_history.json"]:
                write(root / "out" / name, '{"old":1}')
            write(root / "market_data_updater.py", "import sys\nsys.exit(%d)\n" % upd_rc)
            write(root / "validate_market_outputs.py", "import sys\nsys.exit(%d)\n" % val_rc)
            r = subprocess.run(["bash", "-e", "-c", script], cwd=str(root), capture_output=True, text=True, timeout=60)
            left = sorted(p.name for p in (root / "out").iterdir())
            return r, left

    def test_the_generation_step_keeps_the_files_when_both_commands_succeed(self):
        r, left = self.run_market_step(0, 0)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(left, sorted(self.MARKET_FILES + ["scans.json", "historical.json", "index_history.json"]))

    def test_the_generation_step_removes_the_four_files_and_fails_when_either_command_fails(self):
        for upd, val in ((1, 0), (0, 1), (1, 1), (2, 0), (0, 3)):
            r, left = self.run_market_step(upd, val)
            self.assertNotEqual(r.returncode, 0, (upd, val, r.stdout + r.stderr))               # the failure stays visible
            for name in self.MARKET_FILES:
                self.assertNotIn(name, left, (upd, val))                                         # nothing old or unchecked is left to publish
            self.assertEqual(sorted(set(left) & {"scans.json", "historical.json", "index_history.json"}), ["historical.json", "index_history.json", "scans.json"], (upd, val))   # nothing else is touched

    def test_the_validator_is_not_run_after_a_failed_updater(self):
        t = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
        step = t[t.index("Derive and validate market activity data"):t.index("- name: Build site folder")]
        self.assertIn("if python market_data_updater.py && python validate_market_outputs.py; then", step)      # && : the validator only runs after a successful updater
        self.assertEqual(step.count("exit 1"), 1)
        self.assertIn("rm -f out/market_breadth.json out/market_movers.json out/market_activity.json out/market_dma.json", step)

    def test_only_market_activity_may_reach_the_site_from_the_derived_files(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            self.lay_out(root, False)
            for name in self.MARKET_FILES:
                write(root / "out" / name, '{"k":"%s"}' % name)
            r = self.run_step("update.yml", root, None)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            site = sorted(p.name for p in (root / "_site" / "out").iterdir() if p.is_file())
            self.assertIn("market_activity.json", site)                                           # eligible
            for held in ("market_breadth.json", "market_movers.json", "market_dma.json", "index_history.json", "sensex_history.json"):
                self.assertNotIn(held, site)                                                      # held back
            self.assertEqual((root / "_site" / "out" / "market_activity.json").read_bytes(), (root / "out" / "market_activity.json").read_bytes())
        with tempfile.TemporaryDirectory() as t:                                                  # market_data.yml is unchanged: it still copies them all
            root = Path(t)
            self.lay_out(root, False)
            for name in self.MARKET_FILES:
                write(root / "out" / name, '{"k":"%s"}' % name)
            self.assertEqual(self.run_step("market_data.yml", root, None).returncode, 0)
            for name in self.MARKET_FILES + ["index_history.json"]:
                self.assertTrue((root / "_site" / "out" / name).exists(), name)

    def test_a_failed_run_cannot_leave_a_stale_activity_file_in_the_site(self):
        r, left = self.run_market_step(1, 0)
        self.assertNotIn("market_activity.json", left)                                           # removed by the step, so the later copy has nothing to publish

    def site_files(self, root):
        return sorted(p.relative_to(root / "_site").as_posix() for p in (root / "_site").rglob("*") if p.is_file())

    def test_the_daily_build_publishes_the_saved_sensex_file_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            files = self.lay_out(root, False, saved=True)
            r = self.run_step("update.yml", root, None)                                    # the step's own env: SENSEX_PUBLIC_DISPLAY_APPROVED="true"
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((root / "_site" / "out" / "sensex_history.json").read_bytes(), (root / "ledger-branch" / "sensex" / "sensex_history.json").read_bytes())
            for rel in files:                                                              # everything else is copied exactly as before
                if rel == HELD_BACK["update.yml"]:
                    continue
                site_rel = "_site/" + rel if rel == "index.html" else "_site/out/" + (rel[4:] if rel.startswith("out/") else rel)
                self.assertEqual((root / site_rel).read_bytes(), (root / rel).read_bytes(), rel)
            self.assertEqual(self.site_files(root).count("out/sensex_history.json"), 1)

    def test_an_unfit_saved_file_is_removed_but_the_rest_of_the_site_still_publishes(self):
        bad_files = {"not approved": good_doc(False), "wrong schema": dict(good_doc(True), schema_version=2), "not json": "{{{",
                     "wrong key": dict(good_doc(True), instrument=dict(good_doc(True)["instrument"], instrument_key="BSE_INDEX|BSE500"))}
        with tempfile.TemporaryDirectory() as t:
            base = Path(t) / "base"
            base.mkdir()
            self.lay_out(base, False)
            self.assertEqual(self.run_step("update.yml", base, None).returncode, 0)
            want = self.site_files(base)
        for name, doc in bad_files.items():
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                self.lay_out(root, False, saved=doc if isinstance(doc, str) else json.dumps(doc))
                r = self.run_step("update.yml", root, None)
                self.assertEqual(r.returncode, 0, name + r.stdout + r.stderr)              # a SENSEX problem never blocks the site
                self.assertIn("::warning::The SENSEX end-of-day file was not published", r.stdout, name)
                self.assertIn("::error::", r.stdout, name)                                 # and it stays visible
                self.assertFalse((root / "_site" / "out" / "sensex_history.json").exists(), name)
                self.assertEqual(self.site_files(root), want, name)
                self.assertTrue((root / "ledger-branch" / "sensex" / "sensex_history.json").exists(), "the guard touches only the site folder")

    def test_the_daily_build_without_a_saved_file_is_unchanged(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            self.lay_out(root, False)
            r = self.run_step("update.yml", root, None)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("warning", r.stdout)
            self.assertNotIn("out/sensex_history.json", self.site_files(root))

    def test_the_withdrawal_switch_removes_the_file_from_the_daily_build(self):
        for flag in ("false", "", "no", "tru"):
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                self.lay_out(root, False, saved=True)
                r = self.run_step("update.yml", root, flag)
                self.assertEqual(r.returncode, 0, (flag, r.stdout + r.stderr))
                self.assertFalse((root / "_site" / "out" / "sensex_history.json").exists(), flag)

    def test_the_market_data_preview_site_never_carries_sensex(self):
        for flag in (None, "", "false", "no", "tru"):
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                files = self.lay_out(root, True, saved=True)
                r = self.run_step("market_data.yml", root, flag)
                self.assertEqual(r.returncode, 0, (flag, r.stdout + r.stderr))
                self.assertFalse((root / "_site" / "out" / "sensex_history.json").exists(), flag)
                self.assertTrue((root / "out" / "sensex_history.json").exists(), "the guard touches only the site folder, never out/")
                for rel in files:
                    site_rel = "_site/" + rel if rel == "index.html" else "_site/out/" + (rel[4:] if rel.startswith("out/") else rel)
                    self.assertEqual((root / site_rel).read_bytes(), (root / rel).read_bytes(), rel)

    def test_a_broken_guard_fails_the_step_instead_of_publishing(self):
        for name in WORKFLOWS:
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                self.lay_out(root, True, saved=True)
                (root / "sensex_publish.py").unlink()                                      # the guard script is missing: the step stops
                r = self.run_step(name, root, None)
                self.assertNotEqual(r.returncode, 0, name)

    def test_the_guard_runs_after_every_copy_and_the_variables(self):
        expected_env = {"update.yml": "true", "market_data.yml": "false"}
        for name in WORKFLOWS:
            step = step_of(name)
            self.assertEqual(step["env"], {sp.ENV_FLAG: expected_env[name]}, name)         # strings, not YAML booleans
            commands = [l.strip() for l in step["run"].splitlines() if l.strip() and not l.strip().startswith("#")]
            self.assertIn("sensex_publish.py guard --site _site", commands[-1], name)
            text = (ROOT / ".github" / "workflows" / name).read_text()
            build, after = text.split("- name: Build site folder")[1].split("- name: Upload Pages artifact")[0], text.split("- name: Upload Pages artifact")[1]
            self.assertNotIn("sensex", after.lower(), name)
            self.assertLess(build.index("cp out/*.json _site/out/"), build.index("python sensex_publish.py guard"))
            self.assertLess(build.index("cp company_profiles.json _site/out/"), build.index("python sensex_publish.py guard"))
        update = [l.strip() for l in step_of("update.yml")["run"].splitlines() if l.strip() and not l.strip().startswith("#")]
        self.assertEqual(update[-1], 'if ! python sensex_publish.py guard --site _site; then echo "::warning::The SENSEX end-of-day file was not published (see the error above)."; python sensex_publish.py check --site _site; fi')
        self.assertEqual([c for c in update if "sensex" in c.lower()],
                         ["if [ -f ledger-branch/sensex/sensex_history.json ]; then cp ledger-branch/sensex/sensex_history.json _site/out/sensex_history.json; fi", update[-1]])
        market = [l.strip() for l in step_of("market_data.yml")["run"].splitlines() if l.strip() and not l.strip().startswith("#")]
        self.assertEqual(market[-1], "python sensex_publish.py guard --site _site")
        self.assertTrue(all("sensex" not in c.lower() for c in market[:-1]))

    def test_no_other_workflow_mentions_the_guard_or_runs_the_updater(self):
        for p in (ROOT / ".github" / "workflows").glob("*.yml"):
            t = p.read_text().lower()
            if p.name == "publish_site_only.yml":                                            # only inside its copy of update.yml's Build site folder step
                self.assertNotIn("sensex", _without_site_build(p.read_text()).lower(), p.name)
                self.assertNotIn("sensex_data_updater", t, p.name)
                continue
            if p.name not in WORKFLOWS + ["sensex_data.yml"]:
                self.assertNotIn("sensex", t, p.name)
            if p.name != "sensex_data.yml":                                              # sensex_data.yml is the one place that runs the updater (test_sensex_workflow.py)
                self.assertNotIn("sensex_data_updater", t, p.name)
            self.assertEqual("sensex_history" in t, p.name in ("sensex_data.yml", "update.yml"), p.name)


class Gates(unittest.TestCase):
    def test_the_gates_are_open_only_where_the_owner_opened_them(self):
        self.assertIs(sp.PUBLISH_DEFAULT, False)                                          # the built-in defaults still fail closed
        self.assertIs(sx.PUBLIC_DISPLAY_DEFAULT, False)
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("var SENSEX_PAGE_APPROVED=true;"), 1)                  # opened on 2026-12-11 by the owner's approval
        self.assertNotIn("SENSEX_PAGE_APPROVED=false", page)
        self.assertIn('SENSEX_PUBLIC_DISPLAY_APPROVED: "true"', (ROOT / ".github" / "workflows" / "update.yml").read_text())
        self.assertIn('SENSEX_PUBLIC_DISPLAY_APPROVED: "false"', (ROOT / ".github" / "workflows" / "market_data.yml").read_text())
        self.assertIn('SENSEX_PUBLIC_DISPLAY_APPROVED: "true"', (ROOT / ".github" / "workflows" / "sensex_data.yml").read_text())
        self.assertIn("SENSEX", (ROOT / "DATA_RIGHTS.md").read_text(encoding="utf-8"))
        self.assertIn("DEFAULT_APPROVED = False", (ROOT / "sector_publish.py").read_text())      # the sector gate is a different decision and stays closed
        self.assertIn('SECTOR_PUBLIC_DISPLAY_APPROVED: "false"', (ROOT / ".github" / "workflows" / "sector_data.yml").read_text())

    def test_an_unapproved_file_never_passes_the_guard(self):
        self.assertIs(good_doc(approved=sx.public_display_approved({}))["public_display_approved"], False)
        with tempfile.TemporaryDirectory() as t:
            site = Path(t)
            write(site / "out" / "sensex_history.json", good_doc(approved=sx.public_display_approved({})))
            self.assertEqual(quiet(sp.guard, site, {sp.ENV_FLAG: "true"})[0], 1)           # an unapproved file never passes, even with the variable open
            self.assertFalse((site / "out" / "sensex_history.json").exists())

    def test_the_module_is_standard_library_only_and_never_touches_the_network(self):
        code = re.sub(r'""".*?"""', "", (ROOT / "sensex_publish.py").read_text(), flags=re.S)
        imports = sorted(re.findall(r"^(?:import|from) (\w+)", code, flags=re.M))
        self.assertEqual(imports, ["json", "math", "os", "pathlib", "re", "sys"])
        for needle in ("requests", "urllib", "socket", "http", "subprocess", "token", "TOKEN", "UPSTOX", "shutil"):
            self.assertNotIn(needle, code, needle)


if __name__ == "__main__":
    unittest.main()
