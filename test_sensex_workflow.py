"""Tests for .github/workflows/sensex_data.yml (the SENSEX end-of-day pipeline that saves to the data branch, like NIFTY 50) and validate_sensex_output.py. No network, no token.
Run: python3 -m unittest test_sensex_workflow -v

The workflow is checked as text/YAML AND by running its real `run:` commands with bash against stand-ins (a throw-away git remote stands in for the data
branch), using GitHub's own rule that a step after a failed step is skipped (no step here may override that with if: / continue-on-error:).
"""
import copy
import datetime as dt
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
import validate_sensex_output as v

ROOT = Path(__file__).resolve().parent
WF_PATH = ROOT / ".github" / "workflows" / "sensex_data.yml"
FULL = WF_PATH.read_text(encoding="utf-8")
TEXT = "\n".join(l for l in FULL.splitlines() if not l.lstrip().startswith("#"))          # the YAML without its comment lines: the rules apply to what runs, not to what is explained
WF = yaml.safe_load(FULL)
STEPS = WF["jobs"]["update"]["steps"]
SAVE = WF["jobs"]["save"]["steps"]
TODAY = dt.date(2026, 10, 7)
NOW = dt.datetime(2026, 10, 6, 21, 0, tzinfo=sx.mu.IST)


def step(name_part, steps=None):
    found = [s for s in (steps or STEPS) if name_part in (s.get("name") or "")]
    assert len(found) == 1, name_part
    return found[0]


def candles():
    out, d, i = [], dt.date(2026, 9, 28), 0
    while d <= dt.date(2026, 10, 6):
        if d.weekday() < 5:
            c = 81000.0 + 10 * i
            out.append({"date": d.isoformat(), "open": c, "high": c + 5, "low": c - 5, "close": c, "volume": None})
            i += 1
        d += dt.timedelta(days=1)
    return out


def fresh_doc():
    """A valid file whose newest candle is the latest weekday on or before the real today, so the validator's real clock accepts it."""
    end = dt.datetime.now(sx.mu.IST).date()
    while end.weekday() >= 5:
        end -= dt.timedelta(days=1)
    out, d, i = [], end - dt.timedelta(days=9), 0
    while d <= end:
        if d.weekday() < 5:
            c = 81000.0 + 10 * i
            out.append({"date": d.isoformat(), "open": c, "high": c + 5, "low": c - 5, "close": c, "volume": None})
            i += 1
        d += dt.timedelta(days=1)
    return sx.build_doc({"instrument_key": "BSE_INDEX|SENSEX", "instrument_name": "SENSEX"}, out, dt.datetime.now(sx.mu.IST), end.isoformat(), True)


def good(approved=True):
    return sx.build_doc({"instrument_key": "BSE_INDEX|SENSEX", "instrument_name": "SENSEX"}, candles(), NOW, "2026-10-06", approved)


def commands(steps):
    return [(s.get("name"), s["run"]) for s in steps if "run" in s]



def _without_site_build(text):
    """publish_site_only.yml with its "Build site folder" step removed. That step is byte-identical to update.yml's (test_publish_site_only.py)."""
    i = text.index("      - name: Build site folder\n")
    return text[:i] + text[text.index("\n\n", i):]


class Triggers(unittest.TestCase):
    def test_schedule_and_dispatch_only(self):
        on = WF["on"]
        self.assertEqual(sorted(on), ["schedule", "workflow_dispatch"])
        self.assertEqual(on["schedule"], [{"cron": "50 2 * * 2-6"}])                    # Tuesday to Saturday 08:20 IST: after Upstox serves the previous session
        self.assertEqual(on["workflow_dispatch"], {})

    def test_it_runs_before_the_daily_publish(self):
        upd = yaml.safe_load((ROOT / ".github" / "workflows" / "update.yml").read_text())
        self.assertIn({"cron": "30 4 * * 2-6"}, upd[True]["schedule"] if True in upd else upd["on"]["schedule"])   # 10:00 IST, after 08:20 IST

    def test_permissions_concurrency_timeout_and_runner(self):
        self.assertEqual(WF["permissions"], {"contents": "read"})
        self.assertEqual(WF["concurrency"], {"group": "stocklens-sensex", "cancel-in-progress": False})
        u, s = WF["jobs"]["update"], WF["jobs"]["save"]
        self.assertNotIn("permissions", u)                                              # the job with the Upstox token cannot write to the repository
        self.assertEqual(s["permissions"], {"contents": "write"})
        self.assertEqual(s["concurrency"], {"group": "stocklens-ledger", "cancel-in-progress": False})     # one writer of the data branch at a time
        self.assertEqual(s["needs"], "update")
        self.assertEqual(s["if"], "github.ref == 'refs/heads/main'")                    # a run from any other branch only verifies
        for j in (u, s):
            self.assertEqual(j["runs-on"], "ubuntu-latest")
            self.assertLessEqual(j["timeout-minutes"], 15)

    def test_python_311_and_only_requests_is_installed(self):
        self.assertEqual(step("setup-python", STEPS) if False else [x for x in STEPS if x.get("uses", "").startswith("actions/setup-python")][0]["with"], {"python-version": "3.11"})
        self.assertEqual([r for _, r in commands(STEPS) if r.startswith("pip")], ["pip install requests"])
        self.assertEqual([r for _, r in commands(SAVE) if r.startswith("pip")], [])


class Steps(unittest.TestCase):
    def test_only_the_expected_actions_are_used(self):
        self.assertEqual([x["uses"] for x in STEPS if "uses" in x], ["actions/checkout@v4", "actions/setup-python@v5", "actions/checkout@v4", "actions/upload-artifact@v4"])
        self.assertEqual([x["uses"] for x in SAVE if "uses" in x], ["actions/checkout@v4", "actions/setup-python@v5", "actions/download-artifact@v4", "actions/checkout@v4"])
        self.assertNotIn("actions/cache", FULL)
        for banned in ("pages", "deploy", "_site", "upload-pages", "sensex_publish"):
            self.assertNotIn(banned, TEXT.lower())

    def test_no_step_can_run_after_a_failure_or_hide_one(self):
        for x in STEPS + SAVE:
            self.assertNotIn("continue-on-error", x, x.get("name"))
            self.assertTrue("if" not in x or x["if"] == "steps.databranch.outputs.exists == 'true'", x.get("name"))
            self.assertNotIn("|| true", x.get("run", "").replace("grep -v '^sensex/sensex_history\\.json$' || true", "").replace("grep -v -E '^[AM][[:space:]]' || true", ""))

    def test_the_commands_in_order(self):
        names = [n for n, _ in commands(STEPS) if not n is None]
        self.assertEqual(names, ["Look for the data branch", "Restore the saved SENSEX history", "Update SENSEX end-of-day data", "Validate the SENSEX file"])
        self.assertEqual(step("Update SENSEX")["run"], "python sensex_data_updater.py")
        self.assertEqual(step("Validate the SENSEX")["run"], "python validate_sensex_output.py out/sensex_history.json --previous saved/sensex_history.json")
        self.assertEqual(step("Hand over")["with"], {"name": "sensex-history", "path": "out/sensex_history.json", "if-no-files-found": "error", "retention-days": 1})
        self.assertEqual([n for n, _ in commands(SAVE)], ["Verify nothing saved would be lost", "Commit to the data branch"])
        self.assertEqual(step("Verify nothing", SAVE)["run"], "python validate_sensex_output.py handoff/sensex_history.json --previous ledger-branch/sensex/sensex_history.json")

    def test_only_the_one_file_is_read_and_written_on_the_data_branch(self):
        restore = step("Restore")["run"]
        self.assertEqual(sorted(set(re.findall(r"ledger-branch/[\w./-]+", restore))), ["ledger-branch/sensex/sensex_history.json"])
        commit = step("Commit to the data branch", SAVE)["run"]
        self.assertIn("git add -- sensex/sensex_history.json", commit)
        self.assertIn("git push origin HEAD:stocklens-data", commit)
        for banned in ("--force", " -f ", "+HEAD", "git rm", "git mv", "historical", "rm -"):
            self.assertNotIn(banned, commit)
        self.assertEqual(sorted(set(re.findall(r"ledger-branch/[\w./-]+", TEXT))), ["ledger-branch/sensex", "ledger-branch/sensex/sensex_history.json"])   # (mkdir -p of its folder)


class SecretsAndGate(unittest.TestCase):
    def test_the_token_reaches_only_the_update_step(self):
        self.assertEqual(TEXT.count("secrets."), 1)
        self.assertEqual(step("Update SENSEX")["env"]["UPSTOX_ANALYTICS_TOKEN"], "${{ secrets.UPSTOX_ANALYTICS_TOKEN }}")
        for x in STEPS + SAVE:
            if x.get("name") != "Update SENSEX end-of-day data":
                self.assertNotIn("UPSTOX", json.dumps(x), x.get("name"))

    def test_the_update_step_env(self):
        self.assertEqual(step("Update SENSEX")["env"], {"UPSTOX_ANALYTICS_TOKEN": "${{ secrets.UPSTOX_ANALYTICS_TOKEN }}", "SENSEX_PUBLIC_DISPLAY_APPROVED": "true"})
        self.assertEqual(TEXT.count("SENSEX_PUBLIC_DISPLAY_APPROVED"), 1)

    def test_the_checkouts_do_not_keep_credentials_in_the_token_job(self):
        for x in STEPS:
            if x.get("uses", "").startswith("actions/checkout"):
                self.assertIs(x["with"]["persist-credentials"], False)


class Behaviour(unittest.TestCase):
    """Runs the real run: commands of BOTH jobs in order, with GitHub's rule that a failed step stops the job, against a throw-away git remote."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.base = Path(self._t.name)
        self.root = self.base / "work"
        self.root.mkdir()
        shutil.copy(ROOT / "validate_sensex_output.py", self.root / "validate_sensex_output.py")
        self.git = lambda *a, cwd: subprocess.run(["git", "-c", "init.defaultBranch=stocklens-data", "-c", "user.name=t", "-c", "user.email=t@t"] + list(a), cwd=str(cwd), capture_output=True, text=True, check=True)
        self.remote = self.base / "remote.git"
        self.git("init", "-q", "--bare", str(self.remote), cwd=self.base)
        seed = self.base / "seed"
        seed.mkdir()
        self.git("init", "-q", cwd=seed)
        (seed / "historical").mkdir()
        (seed / "historical" / "historical.json").write_text('{"benchmark": "NIFTY 50 untouched"}')
        self.git("add", "-A", cwd=seed)
        self.git("commit", "-qm", "seed", cwd=seed)
        self.git("push", "-q", str(self.remote), "HEAD:stocklens-data", cwd=seed)

    def saved(self, doc):
        """Put a SENSEX file on the data branch, as an earlier run would have."""
        w = self.base / ("w%d" % len(list(self.base.iterdir())))
        self.git("clone", "-q", "-b", "stocklens-data", str(self.remote), str(w), cwd=self.base)
        (w / "sensex").mkdir(exist_ok=True)
        (w / "sensex" / "sensex_history.json").write_text(json.dumps(doc))
        self.git("add", "-A", cwd=w)
        self.git("commit", "-qm", "saved", cwd=w)
        self.git("push", "-q", "origin", "HEAD:stocklens-data", cwd=w)

    def branch_file(self, path):
        r = subprocess.run(["git", "--git-dir", str(self.remote), "show", "stocklens-data:" + path], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None

    def fake_updater(self, body):
        (self.root / "sensex_data_updater.py").write_text(body, encoding="utf-8")

    def run_steps(self, steps, cwd, executed):
        env = dict(os.environ)
        env.pop("UPSTOX_ANALYTICS_TOKEN", None)
        for x in steps:
            if "run" in x:
                if x["run"].startswith("pip ") or x.get("name") == "Look for the data branch":
                    continue
                script = x["run"].replace("python ", '"%s" ' % sys.executable).replace("${{ github.run_id }}", "1")
                e = dict(env)
                e.update({k: str(val) for k, val in (x.get("env") or {}).items() if "${{" not in str(val)})
                r = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=str(cwd), env=e, capture_output=True, text=True, timeout=120)
                executed.append((x["name"], r.returncode))
                if r.returncode != 0:
                    return False, r
            elif x["uses"].startswith("actions/checkout") and x.get("with", {}).get("ref") == "stocklens-data":
                self.git("clone", "-q", "-b", "stocklens-data", str(self.remote), str(cwd / "ledger-branch"), cwd=cwd)
            elif x["uses"].startswith("actions/upload-artifact"):
                (self.base / "artifact").mkdir(exist_ok=True)
                shutil.copy(cwd / "out" / "sensex_history.json", self.base / "artifact" / "sensex_history.json")
                executed.append(("HANDOVER", 0))
            elif x["uses"].startswith("actions/download-artifact"):
                (cwd / "handoff").mkdir()
                shutil.copy(self.base / "artifact" / "sensex_history.json", cwd / "handoff" / "sensex_history.json")
        return True, None

    def run_workflow(self, main=True):
        executed = []
        ok, r = self.run_steps(STEPS, self.root, executed)
        if not ok or not main:
            return executed, ok, r
        save_root = self.base / "save"
        save_root.mkdir()
        shutil.copy(ROOT / "validate_sensex_output.py", save_root / "validate_sensex_output.py")
        ok, r = self.run_steps(SAVE, save_root, executed)
        return executed, ok, r

    def writer(self, doc):
        return "import json, pathlib\npathlib.Path('out').mkdir(exist_ok=True)\npathlib.Path('out/sensex_history.json').write_text(json.dumps(%r))\n" % doc

    def test_first_run_saves_only_the_sensex_file_on_the_data_branch(self):
        doc = fresh_doc()
        self.fake_updater(self.writer(doc))
        ex, ok, r = self.run_workflow()
        self.assertTrue(ok, (r.stdout + r.stderr) if r else "")
        self.assertEqual(ex, [("Restore the saved SENSEX history", 0), ("Update SENSEX end-of-day data", 0), ("Validate the SENSEX file", 0), ("HANDOVER", 0),
                              ("Verify nothing saved would be lost", 0), ("Commit to the data branch", 0)])
        self.assertEqual(json.loads(self.branch_file("sensex/sensex_history.json")), doc)
        self.assertEqual(self.branch_file("historical/historical.json"), '{"benchmark": "NIFTY 50 untouched"}')     # NIFTY 50 history untouched
        names = subprocess.run(["git", "--git-dir", str(self.remote), "show", "--name-status", "--format=", "stocklens-data"], capture_output=True, text=True).stdout.split()
        self.assertEqual(names, ["A", "sensex/sensex_history.json"])

    def test_the_saved_file_is_restored_for_the_updater(self):
        old = fresh_doc()
        self.saved(old)
        self.fake_updater("import json, sys\nd = json.load(open('out/sensex_history.json'))\nsys.exit(0 if d['candles'] else 4)\n")
        ex, ok, r = self.run_workflow(main=False)
        self.assertEqual(ex[1], ("Update SENSEX end-of-day data", 0))
        self.assertTrue((self.root / "saved" / "sensex_history.json").exists())

    def test_an_unchanged_file_makes_no_commit(self):
        doc = fresh_doc()
        self.saved(doc)
        before = subprocess.run(["git", "--git-dir", str(self.remote), "rev-parse", "stocklens-data"], capture_output=True, text=True).stdout
        self.fake_updater("pass\n")                                                       # the restored file stays as it was
        ex, ok, r = self.run_workflow()
        self.assertTrue(ok, (r.stdout + r.stderr) if r else "")
        self.assertEqual(subprocess.run(["git", "--git-dir", str(self.remote), "rev-parse", "stocklens-data"], capture_output=True, text=True).stdout, before)

    def test_a_file_that_loses_saved_dates_is_never_saved(self):
        old = fresh_doc()
        self.saved(old)
        shorter = copy.deepcopy(old)
        shorter["candles"] = shorter["candles"][1:]
        shorter["first_date"], shorter["candle_count"] = shorter["candles"][0]["date"], len(shorter["candles"])
        self.fake_updater(self.writer(shorter))
        ex, ok, r = self.run_workflow()
        self.assertFalse(ok)
        self.assertEqual(ex[-1], ("Validate the SENSEX file", 1))
        self.assertIn("would be lost", r.stdout)
        self.assertEqual(json.loads(self.branch_file("sensex/sensex_history.json")), old)

    def test_a_failing_updater_stops_before_validation_and_before_the_save(self):
        old = fresh_doc()
        self.saved(old)
        self.fake_updater("import sys\nsys.exit(1)\n")
        ex, ok, r = self.run_workflow()
        self.assertFalse(ok)
        self.assertEqual(ex, [("Restore the saved SENSEX history", 0), ("Update SENSEX end-of-day data", 1)])
        self.assertEqual(json.loads(self.branch_file("sensex/sensex_history.json")), old)

    def test_a_failing_validation_stops_before_the_save(self):
        bad = fresh_doc()
        bad["kind"] = "something_else"
        self.fake_updater(self.writer(bad))
        ex, ok, r = self.run_workflow()
        self.assertFalse(ok)
        self.assertEqual(ex[-1], ("Validate the SENSEX file", 1))
        self.assertIsNone(self.branch_file("sensex/sensex_history.json"))

    def test_an_updater_that_writes_nothing_fails_validation(self):
        self.fake_updater("pass\n")
        ex, ok, _ = self.run_workflow()
        self.assertFalse(ok)
        self.assertEqual(ex[-1], ("Validate the SENSEX file", 1))

    def test_a_branch_run_verifies_but_saves_nothing(self):
        self.fake_updater(self.writer(fresh_doc()))
        ex, ok, r = self.run_workflow(main=False)
        self.assertTrue(ok)
        self.assertEqual(ex[-1], ("HANDOVER", 0))
        self.assertIsNone(self.branch_file("sensex/sensex_history.json"))

    def test_the_commit_step_refuses_anything_but_the_one_file(self):
        self.fake_updater(self.writer(fresh_doc()))
        executed = []
        self.assertTrue(self.run_steps(STEPS, self.root, executed)[0])
        save_root = self.base / "save"
        save_root.mkdir()
        shutil.copy(ROOT / "validate_sensex_output.py", save_root / "validate_sensex_output.py")
        pre = [x for x in SAVE if x.get("name") != "Commit to the data branch"]
        self.assertTrue(self.run_steps(pre, save_root, executed)[0])
        (save_root / "ledger-branch" / "historical" / "historical.json").write_text("tampered")
        self.git("add", "-A", cwd=save_root / "ledger-branch")                          # something outside sensex/ is staged
        ok, r = self.run_steps([step("Commit to the data branch", SAVE)], save_root, executed)
        self.assertFalse(ok)
        self.assertIn("only sensex/sensex_history.json", r.stdout)
        self.assertEqual(self.branch_file("historical/historical.json"), '{"benchmark": "NIFTY 50 untouched"}')

    def test_the_update_step_sees_the_true_flag_and_no_real_token(self):
        self.fake_updater("import os, sys\nsys.exit(0 if os.environ.get('SENSEX_PUBLIC_DISPLAY_APPROVED') == 'true' and not os.environ.get('UPSTOX_ANALYTICS_TOKEN') else 3)\n")
        ex, ok, _ = self.run_workflow(main=False)
        self.assertEqual(ex[1], ("Update SENSEX end-of-day data", 0))

    def test_the_other_steps_get_no_secret_and_no_flag(self):
        for name in ("Validate the SENSEX", "Restore", "Look for the data branch"):
            self.assertNotIn("env", step(name))
        for x in SAVE:
            self.assertNotIn("env", x)


class Validator(unittest.TestCase):
    def check(self, doc, today=TODAY):
        return v.problems(doc, today)

    def test_the_updaters_own_output_is_valid(self):
        self.assertEqual(self.check(good()), [])
        self.assertEqual(self.check(good(approved=False)), [])

    def test_constants_agree_with_the_updater(self):
        self.assertEqual((v.KIND, v.SCHEMA_VERSION, v.KEY, v.LABEL), (sx.KIND, sx.SCHEMA_VERSION, sx.VERIFIED_KEY, sx.LABEL))
        self.assertEqual(v.TOP_KEYS, set(good()))
        self.assertEqual(set(good()["latest"]), {"date", "close", "prev_close", "change_pct"})          # the existing schema (v1), unchanged
        self.assertEqual(v.MAX_STALE_DAYS, sx.MAX_STALE_DAYS)
        self.assertEqual(v.DEFAULT_PATH.as_posix().split("/out/")[-1], "sensex_history.json")
        self.assertEqual(v.DEFAULT_PATH.parent.name, sx.OUT_FILE.parent.name)

    def test_the_approval_flag_must_be_a_boolean(self):
        for val in ("true", "false", 1, 0, None):
            d = good()
            d["public_display_approved"] = val
            self.assertTrue(any("public_display_approved" in m for m in self.check(d)), repr(val))
        d = good()
        del d["public_display_approved"]
        self.assertTrue(self.check(d))

    def test_wrong_identity_is_refused(self):
        def bad(f):
            d = good()
            f(d)
            return d
        cases = {
            "kind": bad(lambda d: d.update(kind="index_history")), "schema": bad(lambda d: d.update(schema_version=2)),
            "schema bool": bad(lambda d: d.update(schema_version=True)),
            "interval": bad(lambda d: d.update(interval="1min")), "freshness": bad(lambda d: d.update(freshness="LIVE")),
            "key": bad(lambda d: d["instrument"].update(instrument_key="BSE_INDEX|BSE500")),
            "key nse": bad(lambda d: d["instrument"].update(instrument_key="NSE_INDEX|Nifty 50")),
            "label": bad(lambda d: d["instrument"].update(label="NIFTY 50")), "exchange": bad(lambda d: d["instrument"].update(exchange="NSE")),
            "segment": bad(lambda d: d["instrument"].update(segment="NSE_INDEX")), "type": bad(lambda d: d["instrument"].update(instrument_type="EQ")),
            "no instrument": bad(lambda d: d.pop("instrument")), "instrument list": bad(lambda d: d.update(instrument=[])),
            "extra field": bad(lambda d: d.update(extra=1)), "missing field": bad(lambda d: d.pop("source")),
            "generated_at": bad(lambda d: d.update(generated_at="yesterday")),
        }
        for name, d in cases.items():
            self.assertTrue(self.check(d), name)

    def test_malformed_candles_are_refused(self):
        def bad(f):
            d = good()
            f(d["candles"])
            return d
        cases = {
            "empty": bad(lambda c: c.clear()), "not a dict": bad(lambda c: c.__setitem__(1, [1, 2])), "bad date": bad(lambda c: c[1].update(date="2026-02-30")),
            "date text": bad(lambda c: c[1].update(date="Oct 1")), "zero close": bad(lambda c: c[2].update(close=0)), "negative open": bad(lambda c: c[2].update(open=-1)),
            "text close": bad(lambda c: c[2].update(close="81000")), "bool close": bad(lambda c: c[2].update(close=True)),
            "nan": bad(lambda c: c[2].update(close=float("nan"))), "inf": bad(lambda c: c[2].update(high=float("inf"))),
            "high below low": bad(lambda c: c[2].update(high=1.0, low=5.0)), "zero volume": bad(lambda c: c[2].update(volume=0)),
            "float volume": bad(lambda c: c[2].update(volume=1.5)), "extra key": bad(lambda c: c[2].update(x=1)), "missing key": bad(lambda c: c[2].pop("low")),
            "duplicate": bad(lambda c: c.append(dict(c[-1]))), "descending": bad(lambda c: c.reverse()), "swapped": bad(lambda c: c.insert(0, c.pop())),
            "candles not a list": None,
        }
        for name, d in cases.items():
            if d is None:
                d = good()
                d["candles"] = {"a": 1}
            self.assertTrue(self.check(d), name)

    def test_stale_and_future_data_is_refused(self):
        self.assertEqual(self.check(good(), dt.date(2026, 10, 13)), [])                    # exactly 7 days after the last candle
        self.assertTrue(any("days old" in m for m in self.check(good(), dt.date(2026, 10, 14))))
        self.assertTrue(any("future" in m for m in self.check(good(), dt.date(2026, 10, 5))))

    def test_inconsistent_summary_fields_are_refused(self):
        def bad(f):
            d = good()
            f(d)
            return d
        cases = {
            "count": bad(lambda d: d.update(candle_count=3)), "count bool": bad(lambda d: d.update(candle_count=True)),
            "first_date": bad(lambda d: d.update(first_date="2026-09-01")), "last_date": bad(lambda d: d.update(last_date="2026-10-02")),
            "as_of": bad(lambda d: d.update(as_of="2026-10-02")),
            "latest date": bad(lambda d: d["latest"].update(date="2026-10-02")), "latest close": bad(lambda d: d["latest"].update(close=1.0)),
            "latest prev": bad(lambda d: d["latest"].update(prev_close=1.0)), "latest change_pct": bad(lambda d: d["latest"].update(change_pct=9.99)),
            "latest fields": bad(lambda d: d["latest"].pop("change_pct")), "latest not dict": bad(lambda d: d.update(latest=5)),
            "change without previous": bad(lambda d: d["latest"].update(prev_close=None)),
            "freshness source": bad(lambda d: d["freshness_detail"].update(source_date="2026-10-02")),
        }
        for name, d in cases.items():
            self.assertTrue(self.check(d), name)

    def test_a_non_object_is_refused(self):
        for d in ([], "x", 5, None, [good()]):
            self.assertTrue(self.check(d))


class Previous(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)
        self.old, self.new = self.dir / "old.json", self.dir / "new.json"

    def write(self, p, d):
        p.write_text(d if isinstance(d, str) else json.dumps(d), encoding="utf-8")

    def test_no_previous_file_is_fine(self):
        self.write(self.new, good())
        self.assertEqual(v.against_previous(self.new, self.dir / "absent.json"), [])

    def test_the_same_or_a_longer_history_is_fine(self):
        self.write(self.old, good())
        self.write(self.new, good())
        self.assertEqual(v.against_previous(self.new, self.old), [])
        shorter = good()
        shorter["candles"] = shorter["candles"][:-1]
        self.write(self.old, shorter)
        self.assertEqual(v.against_previous(self.new, self.old), [])

    def test_lost_dates_earlier_end_other_key_or_a_foreign_previous_file_are_refused(self):
        self.write(self.old, good())
        lost = good()
        lost["candles"] = lost["candles"][1:]
        self.write(self.new, lost)
        self.assertTrue(any("would be lost" in m for m in v.against_previous(self.new, self.old)))
        earlier = good()
        earlier["as_of"] = "2026-10-01"
        self.write(self.new, earlier)
        self.assertTrue(any("earlier than the saved file" in m for m in v.against_previous(self.new, self.old)))
        other = good()
        other["instrument"]["instrument_key"] = "BSE_INDEX|OTHER"
        self.write(self.new, other)
        self.assertTrue(any("instrument key" in m for m in v.against_previous(self.new, self.old)))
        self.write(self.new, good())
        for foreign in ("{{{", "[1]", '{"kind": "x"}'):
            self.write(self.old, foreign)
            self.assertTrue(v.against_previous(self.new, self.old), foreign)


class ValidatorCommand(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)

    def run_main(self, args):
        return subprocess.run([sys.executable, "-B", str(ROOT / "validate_sensex_output.py")] + args, capture_output=True, text=True, timeout=60, cwd=str(self.dir))

    def test_a_missing_file_is_a_failure(self):
        r = self.run_main([str(self.dir / "nope.json")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not exist", r.stdout)

    def test_unreadable_oversized_and_nonstrict_files_fail(self):
        p = self.dir / "f.json"
        for text in ("", "{{{", "[1,2", '{"a": NaN}', '{"a": Infinity}', "﻿"):
            p.write_text(text, encoding="utf-8")
            self.assertEqual(self.run_main([str(p)]).returncode, 1, repr(text))
        p.write_bytes(b"\xff\xfe\x00bad")
        self.assertEqual(self.run_main([str(p)]).returncode, 1)
        p.write_text(" " * (v.MAX_BYTES + 1), encoding="utf-8")
        r = self.run_main([str(p)])
        self.assertEqual(r.returncode, 1)
        self.assertIn("larger than the safety limit", r.stdout)

    def test_a_valid_file_passes(self):
        p = self.dir / "ok.json"
        p.write_text(json.dumps(fresh_doc()), encoding="utf-8")
        r = self.run_main([str(p)])
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "SENSEX output is valid."), r.stdout + r.stderr)
        r = self.run_main([str(p), "--previous", str(self.dir / "absent.json")])
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "SENSEX output is valid."), r.stdout + r.stderr)
        r = self.run_main([str(p), "--previous", str(p)])
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_shorter_file_fails_against_the_previous_one(self):
        old, new = self.dir / "old.json", self.dir / "new.json"
        d = fresh_doc()
        old.write_text(json.dumps(d), encoding="utf-8")
        d["candles"] = d["candles"][1:]
        d["first_date"], d["candle_count"] = d["candles"][0]["date"], len(d["candles"])
        new.write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(self.run_main([str(new)]).returncode, 0)
        r = self.run_main([str(new), "--previous", str(old)])
        self.assertEqual(r.returncode, 1)
        self.assertIn("would be lost", r.stdout)

    def test_failures_print_no_prices_credentials_or_contents(self):
        d = good()
        d["candles"][3]["close"] = 0
        d["secret_note"] = "SECRET-TOKEN-abc123"
        p = self.dir / "bad.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        r = self.run_main([str(p)])
        self.assertEqual(r.returncode, 1)
        out = r.stdout + r.stderr
        self.assertNotIn("SECRET-TOKEN-abc123", out)
        self.assertNotRegex(out, r"\b8\d{4}(\.\d+)?\b")
        self.assertIn("malformed candle", out)

    def test_bad_arguments_are_rejected(self):
        for args in (["a", "b"], ["--previous"], ["--other", "x"], ["a", "--prev", "b"]):
            self.assertEqual(self.run_main(args).returncode, 2, args)

    def test_it_is_standard_library_only_and_read_only(self):
        code = re.sub(r'""".*?"""', "", (ROOT / "validate_sensex_output.py").read_text(), flags=re.S)
        self.assertEqual(sorted(set(re.findall(r"^(?:import|from) (\w+)", code, flags=re.M))), ["datetime", "json", "math", "pathlib", "re", "sys"])
        for needle in ("requests", "urllib", "socket", "http", "subprocess", "environ", "getenv", "token", "TOKEN", "write_text", "write_bytes", "open(", "unlink", "rename", "replace("):
            self.assertNotIn(needle, code, needle)


class Protection(unittest.TestCase):
    def test_exactly_one_workflow_runs_the_updater(self):
        runners = [p.name for p in (ROOT / ".github" / "workflows").glob("*.yml") if "sensex_data_updater" in p.read_text()]
        self.assertEqual(runners, ["sensex_data.yml"])
        for name in ("update.yml", "market_data.yml"):
            t = (ROOT / ".github" / "workflows" / name).read_text()
            self.assertNotIn("sensex_data_updater", t)
            self.assertNotIn("validate_sensex_output", t)
            self.assertNotIn("UPSTOX_ANALYTICS_TOKEN }}\n          SENSEX", t)

    def test_the_publishing_workflows_carry_the_guard_once(self):
        for name in ("update.yml", "market_data.yml"):
            t = (ROOT / ".github" / "workflows" / name).read_text()
            self.assertEqual(t.count("sensex_publish.py guard --site _site"), 1)

    def test_other_workflows_do_not_mention_sensex_at_all(self):
        for p in (ROOT / ".github" / "workflows").glob("*.yml"):
            if p.name == "publish_site_only.yml":                                            # only inside its copy of update.yml's Build site folder step
                self.assertNotIn("sensex", _without_site_build(p.read_text()).lower(), p.name)
            elif p.name not in ("update.yml", "market_data.yml", "sensex_data.yml"):
                self.assertNotIn("sensex", p.read_text().lower(), p.name)


if __name__ == "__main__":
    unittest.main()
