"""
Offline tests: the website-side check of signed news publications and the replay decision (news_admin/publication.py).

The signed fixtures are made by the News Admin page's own WebCrypto code (tests/news_publication_fixtures.js, run in Node.js),
so these tests prove that what the browser signs is what the Python build accepts, and that every replay, rollback, stale,
tampered, private-field and wrong-key case is refused. Development prototype only: no workflow calls this module yet.
Skipped when Node.js 18+ is not installed.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from news_admin import publication as PB

ROOT = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
NOW = dt.datetime(2026, 12, 12, 13, 0, 0, tzinfo=PB.IST)


def node_ok():
    if not NODE:
        return False
    try:
        v = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        return int(v.lstrip("v").split(".")[0]) >= 18
    except Exception:
        return False


@unittest.skipUnless(node_ok(), "Node.js 18+ is needed to build the signed fixtures")
class PublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="newspub-")
        subprocess.run([NODE, os.path.join(ROOT, "tests", "news_publication_fixtures.js"), cls.tmp], check=True, capture_output=True, timeout=120)
        cls.f = {}
        for name in os.listdir(cls.tmp):
            with open(os.path.join(cls.tmp, name), "rb") as fh:
                cls.f[name[:-5]] = fh.read()
        cls.trust_text = cls.f["trust"].decode()
        cls.trust = PB.load_trust(cls.trust_text)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def state_of(self, name):
        doc, problems = PB.check_publication(self.f[name], self.trust)
        self.assertEqual(problems, [])
        return PB.state_text(doc, NOW)

    def decide(self, candidate, live=("absent", None), cache=("absent", None), snapshot=None, display=True, trust=None, now=NOW, mode="accept"):
        return PB.decide(self.trust_text if trust is None else trust, None if candidate is None else self.f[candidate], live, cache,
                         None if snapshot is None else self.f[snapshot], now, display, mode)

    def digest(self, name):
        return json.loads(self.f[name])["payload_sha256"]

    def trust_v2(self, bootstrap=None, expires="2026-12-13T13:00:00+05:30", **extra):
        """version 2 trust file; bootstrap = fixture name (its digest is named) or None (both fields null)"""
        t = dict(json.loads(self.trust_text), version=2,
                 bootstrap_payload_sha256=self.digest(bootstrap) if bootstrap else None, bootstrap_expires_at=expires if bootstrap else None)
        t.update(extra)
        return json.dumps(t)

    # ------------------------------------------------------------------------------------------ the file itself
    def test_browser_signatures_verify_in_python(self):
        for name in ("p100", "p200", "p500_empty", "p800_unicode"):
            doc, problems = PB.check_publication(self.f[name], self.trust)
            self.assertEqual(problems, [], name)
            self.assertEqual(doc["payload"]["key_id"], self.trust["key_id"])

    def test_canonical_json_is_identical_in_javascript_and_python(self):
        for value, js in json.loads(self.f["canonical_cases"]):
            self.assertEqual(PB.canonical(value), js)
        for name in ("p100", "p800_unicode"):
            self.assertEqual(PB.canonical(json.loads(self.f[name])), self.f[name].decode())

    def test_refused_files(self):
        good = self.f["p200"].decode()
        doc = json.loads(good)
        cases = {
            "pretty": json.dumps(doc, indent=2), "trailing newline": good + "\n", "duplicate key": good.replace('{"format":', '{"format":"x","format":', 1),
            "float": good.replace('"version":1', '"version":1.0', 1), "nan": good.replace('"version":1', '"version":NaN', 1),
            "extra field": PB.canonical(dict(doc, note="x")), "missing field": PB.canonical({k: v for k, v in doc.items() if k != "signature"}),
            "count": PB.canonical(dict(doc, payload=dict(doc["payload"], count=9))),
            "audience": PB.canonical(dict(doc, payload=dict(doc["payload"], audience="example.com"))),
            "sequence bool": PB.canonical(dict(doc, payload=dict(doc["payload"], sequence=True))),
            "changed item": good.replace("Company 1 receives", "Company 1 obtains", 1),
            "bad signature": PB.canonical(dict(doc, signature="A" * 86 + "==")),
            "not json": good[:-1], "not utf-8": b"\xff\xfe" + good.encode(),
            "too large": b'"' + b"x" * PB.MAX_BYTES + b'"',
        }
        for name, data in cases.items():
            d, problems = PB.check_publication(data if isinstance(data, bytes) else data.encode(), self.trust)
            self.assertIsNone(d, name)
            self.assertTrue(problems, name)
        # recomputed hash after changing an item: the signature fails
        p2 = dict(doc["payload"], items=[dict(doc["payload"]["items"][0], headline="Changed")] + doc["payload"]["items"][1:])
        forged = dict(doc, payload=p2, payload_sha256=hashlib.sha256(PB.canonical(p2).encode()).hexdigest())
        d, problems = PB.check_publication(PB.canonical(forged).encode(), self.trust)
        self.assertIsNone(d)
        self.assertIn("signature", problems[0])

    def test_private_and_unknown_fields_repeated_ids_and_booleans_are_refused_even_when_signed(self):
        for name, needle in (("p600_private", "private_or_unknown_fields"), ("p700_dupe", "repeated id"), ("p950_bool", "true or false")):
            d, problems = PB.check_publication(self.f[name], self.trust)
            self.assertIsNone(d, name)
            self.assertIn(needle, " ".join(problems), name)

    def test_another_key_is_refused(self):
        d, problems = PB.check_publication(self.f["p900_otherkey"], self.trust)
        self.assertIsNone(d)
        self.assertIn("not signed by the trusted key", problems[0])
        other = PB.load_trust(self.f["trust_other"].decode())
        d, problems = PB.check_publication(self.f["p200"], other)
        self.assertIsNone(d)

    def test_trust_file_checks(self):
        t = json.loads(self.trust_text)
        for bad in (dict(t, key_id="k_0000000000000000"), dict(t, public_key="A" * 122 + "=="), dict(t, minimum_sequence=-1),
                    dict(t, minimum_sequence=True), dict(t, max_age_hours=0), dict(t, audience="x"), dict(t, extra=1)):
            with self.assertRaises(ValueError):
                PB.load_trust(json.dumps(bad))

    # ------------------------------------------------------------------------------------------ replay decisions
    # ------------------------------------------------------------------------------------------ R1: no automatic first publication
    def test_no_anchor_and_no_bootstrap_fails_closed_even_for_a_fresh_valid_export(self):
        for trust in (self.trust_text, self.trust_v2(None)):                       # version 1, and version 2 with null bootstrap
            for name in ("p100", "p200", "p500_empty"):
                r = self.decide(name, trust=trust)
                self.assertEqual((r["action"], r["news"], r["state"], r["new_anchor"]), ("none", None, None, False), name)
                self.assertIn("no owner-named bootstrap", " ".join(r["reasons"]))

    def test_the_owner_named_bootstrap_is_accepted_before_its_expiry_and_writes_the_anchor(self):
        r = self.decide("p200", trust=self.trust_v2("p200"))
        self.assertEqual((r["action"], r["accepted"], r["new_anchor"]), ("accept", 200, True))
        self.assertEqual(PB.parse_state(r["state"])["sequence"], 200)
        self.assertEqual(r["news"], self.f["p200"].decode())

    def test_the_bootstrap_is_refused_at_and_after_its_expiry(self):
        for expires in ("2026-12-12T13:00:00+05:30", "2026-12-12T12:59:59+05:30", "2026-01-01T00:00:00+05:30"):
            r = self.decide("p200", trust=self.trust_v2("p200", expires=expires))
            self.assertEqual(r["action"], "none", expires)
            self.assertIn("bootstrap expired", " ".join(r["reasons"]))

    def test_only_the_exact_named_publication_is_accepted_old_newer_or_unpublished_ones_are_refused(self):
        trust = self.trust_v2("p200")
        for name in ("p100", "p200_other", "p500_empty", "p800_unicode"):          # older, same number, newer unpublished, other
            r = self.decide(name, trust=trust)
            self.assertEqual(r["action"], "none", name)
            self.assertIn("not the owner-named bootstrap", " ".join(r["reasons"]), name)

    def test_the_digest_is_recomputed_a_claimed_digest_does_not_help(self):
        doc = json.loads(self.f["p100"])
        doc["payload_sha256"] = self.digest("p200")                                # claims the named digest, content is p100
        forged = PB.canonical(doc).encode()
        self.f["forged_claim"] = forged
        try:
            r = self.decide("forged_claim", trust=self.trust_v2("p200"))
            self.assertEqual(r["action"], "none")
            self.assertIn("changed after signing", " ".join(r["reasons"]))
        finally:
            del self.f["forged_claim"]

    def test_the_bootstrap_cannot_pass_other_checks(self):
        for name in ("p600_private", "p900_otherkey", "p700_dupe"):
            t = self.trust_v2(None)
            t = json.loads(t)
            t["bootstrap_payload_sha256"], t["bootstrap_expires_at"] = self.digest(name), "2026-12-13T13:00:00+05:30"
            self.assertEqual(self.decide(name, trust=json.dumps(t))["action"], "none", name)
        r = self.decide("p100", trust=self.trust_v2("p100", minimum_sequence=150))
        self.assertIn("below the trusted minimum", " ".join(r["reasons"]))

    def test_the_bootstrap_is_ignored_once_an_anchor_exists(self):
        trust = self.trust_v2("p100")                                              # names an OLDER publication
        r = self.decide("p100", live=("ok", self.state_of("p200")), trust=trust)
        self.assertEqual(r["action"], "none")
        self.assertIn("replay", " ".join(r["reasons"]))
        self.assertEqual(self.decide("p200", live=("ok", self.state_of("p200")), trust=trust)["action"], "accept")

    def test_anchor_loss_after_normal_operation_does_not_reopen_a_replay_window(self):
        # U1: the site ran with an anchor, both anchors are lost, a thief replays a recent older or unpublished export
        for trust in (self.trust_text, self.trust_v2(None), self.trust_v2("p200", expires="2026-12-12T08:00:00+05:30")):
            for name in ("p100", "p200", "p500_empty"):
                self.assertEqual(self.decide(name, trust=trust)["action"], "none", name)

    def test_trust_file_version_2_checks(self):
        t = json.loads(self.trust_v2("p200"))
        bad = [dict(t, bootstrap_expires_at=None), dict(t, bootstrap_payload_sha256=None), dict(t, bootstrap_payload_sha256="ABC"),
               dict(t, bootstrap_payload_sha256=t["bootstrap_payload_sha256"].upper()), dict(t, bootstrap_expires_at="2026-12-13"),
               dict(t, bootstrap_expires_at="2026-12-13T13:00:00Z"), dict(t, version=3), dict(t, version=1),
               {k: v for k, v in t.items() if k != "bootstrap_expires_at"}, dict(json.loads(self.trust_text), bootstrap_payload_sha256=None)]
        for b in bad:
            with self.assertRaises(ValueError, msg=json.dumps(b)[:120]):
                PB.load_trust(json.dumps(b))
        self.assertIsNone(PB.load_trust(self.trust_text)["bootstrap"])
        self.assertIsNone(PB.load_trust(self.trust_v2(None))["bootstrap"])
        self.assertEqual(PB.load_trust(json.dumps(t))["bootstrap"][0], self.digest("p200"))

    # ------------------------------------------------------------------------------------------ R3: carry-forward mode (market_data.yml)
    def test_carry_forward_never_accepts_a_candidate(self):
        for trust in (self.trust_text, self.trust_v2("p300_stale"), self.trust_v2("p200")):
            for live in (("absent", None), ("ok", self.state_of("p100"))):
                r = self.decide("p200", live=live, trust=trust, mode="carry-forward")
                self.assertNotEqual(r["action"], "accept")
                self.assertFalse(r["new_anchor"])
                self.assertIn("carry-forward mode", " ".join(r["reasons"]))

    def test_carry_forward_redeploys_only_the_exact_anchored_verified_publication(self):
        anchor = self.state_of("p200")
        r = self.decide(None, live=("ok", anchor), snapshot="p200", mode="carry-forward")
        self.assertEqual((r["action"], r["accepted"], r["news"]), ("keep", 200, self.f["p200"].decode()))
        self.assertEqual(r["state"].strip(), anchor.strip(), "the anchor is carried unchanged")
        for snap in ("p100", "p200_other", "p900_otherkey", "p600_private"):         # older, same number other content, wrong key, invalid
            r = self.decide(None, live=("ok", anchor), snapshot=snap, mode="carry-forward")
            self.assertEqual((r["action"], r["news"]), ("none", None), snap)
            self.assertEqual(PB.parse_state(r["state"])["sequence"], 200, "the anchor is still carried")

    def test_carry_forward_uses_the_higher_anchor_so_a_stale_live_copy_is_not_redeployed(self):
        r = self.decide(None, live=("ok", self.state_of("p100")), cache=("ok", self.state_of("p200")), snapshot="p100", mode="carry-forward")
        self.assertEqual((r["action"], r["news"]), ("none", None))
        self.assertEqual(PB.parse_state(r["state"])["sequence"], 200)

    def test_carry_forward_without_any_anchor_deploys_no_news_and_no_state(self):
        r = self.decide(None, snapshot="p200", trust=self.trust_v2("p200"), mode="carry-forward")
        self.assertEqual((r["action"], r["news"], r["state"]), ("none", None, None))

    def test_carry_forward_keeps_the_existing_abort_when_no_anchor_can_be_read(self):
        r = self.decide(None, live=("error", None), cache=("absent", None), mode="carry-forward")
        self.assertEqual(r["action"], "abort")

    def test_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self.decide("p200", mode="publish")

    def test_newer_publication_is_accepted(self):
        r = self.decide("p200", live=("ok", self.state_of("p100")))
        self.assertEqual((r["action"], r["accepted"], r["new_anchor"]), ("accept", 200, True))

    def test_the_same_publication_again_is_accepted_without_a_new_anchor_and_without_freshness(self):
        old_anchor = self.state_of("p100")
        later = NOW + dt.timedelta(days=30)
        r = PB.decide(self.trust_text, self.f["p100"], ("ok", old_anchor), ("absent", None), None, later, True)
        self.assertEqual((r["action"], r["new_anchor"]), ("accept", False))
        self.assertEqual(r["state"].strip(), old_anchor.strip())

    def test_replay_of_an_older_publication_is_refused_and_the_live_one_is_kept(self):
        anchor = self.state_of("p200")
        r = self.decide("p100", live=("ok", anchor), snapshot="p200")
        self.assertEqual((r["action"], r["accepted"]), ("keep", 200))
        self.assertIn("replay", " ".join(r["reasons"]))
        self.assertEqual(r["news"], self.f["p200"].decode())
        self.assertEqual(PB.parse_state(r["state"])["sequence"], 200)
        r = self.decide("p100", live=("ok", anchor))                       # no snapshot to fall back to
        self.assertEqual((r["action"], r["news"]), ("none", None))
        self.assertEqual(PB.parse_state(r["state"])["sequence"], 200, "the anchor is carried forward")

    def test_replay_is_refused_when_only_the_cache_anchor_is_available(self):
        r = self.decide("p100", live=("error", None), cache=("ok", self.state_of("p200")))
        self.assertEqual(r["action"], "none")
        self.assertIn("replay", " ".join(r["reasons"]))

    def test_the_higher_anchor_wins_when_the_live_copy_is_stale(self):
        r = self.decide("p100", live=("ok", self.state_of("p100")), cache=("ok", self.state_of("p200")))
        self.assertEqual(r["action"], "none")
        self.assertEqual(PB.parse_state(r["state"])["sequence"], 200)

    def test_a_different_publication_with_the_accepted_number_is_refused(self):
        r = self.decide("p200_other", live=("ok", self.state_of("p200")))
        self.assertEqual(r["action"], "none")
        self.assertIn("conflict", " ".join(r["reasons"]))

    def test_conflicting_anchors_accept_nothing_new(self):
        a, b = self.state_of("p200"), self.state_of("p200_other")
        self.assertEqual(self.decide("p500_empty", live=("ok", a), cache=("ok", b))["action"], "none")

    def test_stale_and_future_exports_are_refused(self):
        for name in ("p300_stale", "p400_future"):
            r = self.decide(name, live=("ok", self.state_of("p200")))
            self.assertEqual(r["action"], "none", name)
            self.assertIn("stale", " ".join(r["reasons"]), name)
            r = self.decide(name)
            self.assertEqual(r["action"], "none", name + " as a first publication")

    def test_minimum_sequence_floor(self):
        t = json.loads(self.trust_text)
        t["minimum_sequence"] = 150
        r = self.decide("p100", trust=json.dumps(t))
        self.assertEqual(r["action"], "none")
        self.assertIn("below the trusted minimum", " ".join(r["reasons"]))
        anchor = ("ok", self.state_of("p100"))
        self.assertEqual(self.decide("p200", live=anchor, trust=json.dumps(t))["action"], "accept")
        t2 = json.loads(self.trust_v2("p100"))
        t2["minimum_sequence"] = 150
        self.assertEqual(self.decide("p100", trust=json.dumps(t2))["action"], "none", "a bootstrap below the floor is refused")

    def test_abort_when_the_last_accepted_state_cannot_be_read(self):
        for live, cache in ((("error", None), ("error", None)), (("error", None), ("absent", None)), (("absent", None), ("error", None)),
                            (("ok", "{not json"), ("absent", None)), (("ok", '{"format":"x"}'), ("error", None))):
            r = self.decide("p200", live=live, cache=cache)
            self.assertEqual(r["action"], "abort", (live, cache))
            self.assertIsNone(r["state"])

    def test_one_readable_anchor_is_enough(self):
        r = self.decide("p200", live=("error", None), cache=("ok", self.state_of("p100")))
        self.assertEqual(r["action"], "accept")

    def test_no_trust_file_means_news_is_not_set_up(self):
        r = PB.decide(None, self.f["p200"], now=NOW)
        self.assertEqual((r["action"], r["news"], r["state"]), ("skip", None, None))

    def test_invalid_candidate_keeps_the_live_publication(self):
        for name in ("p600_private", "p900_otherkey", None):
            r = self.decide(name, live=("ok", self.state_of("p200")), snapshot="p200")
            self.assertEqual(r["action"], "keep", name)

    def test_a_tampered_live_snapshot_is_not_used(self):
        r = self.decide("p100", live=("ok", self.state_of("p200")), snapshot="p200_other")
        self.assertEqual((r["action"], r["news"]), ("none", None))

    def test_display_gate(self):
        r = self.decide("p100", display=False, trust=self.trust_v2("p100"))
        self.assertEqual(r["action"], "accept")
        self.assertIsNone(r["news"])
        self.assertIsNotNone(r["state"], "the anchor is deployed even while display is off")

    def test_command_line(self):
        out = os.path.join(self.tmp, "site")
        paths = {k: os.path.join(self.tmp, k + ".json") for k in ("trust", "p100", "p200")}
        anchor = os.path.join(self.tmp, "anchor.json")
        with open(anchor, "w") as f:
            f.write(self.state_of("p200"))
        run = lambda *a: subprocess.run([sys.executable, "-m", "news_admin.publication", *a], cwd=ROOT, capture_output=True, text=True, timeout=60)
        r = run("decide", "--trust", paths["trust"], "--candidate", paths["p100"], "--live-state", anchor, "--live-state-status", "ok",
                "--display-approved", "true", "--out", out, "--now", "2026-12-12T13:00:00+05:30")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["action"], "none")
        self.assertTrue(os.path.exists(os.path.join(out, "news_state.json")))
        self.assertFalse(os.path.exists(os.path.join(out, "news.json")))
        r = run("decide", "--trust", paths["trust"], "--candidate", paths["p200"], "--live-state-status", "error", "--out", out, "--now", "2026-12-12T13:00:00+05:30")
        self.assertEqual(r.returncode, 2, "abort: the deploy must not run")
        r = run("verify", "--trust", paths["trust"], "--file", paths["p200"])
        self.assertEqual(r.returncode, 0)
        self.assertTrue(json.loads(r.stdout)["valid"])
        # carry-forward refuses a candidate argument outright, and redeploys the anchored live publication
        r = run("decide", "--mode", "carry-forward", "--trust", paths["trust"], "--candidate", paths["p200"], "--out", out)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not allowed in carry-forward mode", r.stderr)
        r = run("decide", "--mode", "carry-forward", "--trust", paths["trust"], "--live-state", anchor, "--live-state-status", "ok",
                "--live-snapshot", paths["p200"], "--display-approved", "true", "--out", out, "--now", "2026-12-12T13:00:00+05:30")
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual((res["action"], res["mode"], res["new_anchor"]), ("keep", "carry-forward", False))
        with open(os.path.join(out, "news.json"), "rb") as f:
            self.assertEqual(f.read(), self.f["p200"])
        # first publication without a bootstrap: no news, no state (R1)
        out2 = os.path.join(self.tmp, "site2")
        r = run("decide", "--trust", paths["trust"], "--candidate", paths["p200"], "--display-approved", "true", "--out", out2, "--now", "2026-12-12T13:00:00+05:30")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["action"], "none")
        self.assertFalse(os.path.exists(os.path.join(out2, "news.json")) or os.path.exists(os.path.join(out2, "news_state.json")))


class P256Tests(unittest.TestCase):
    """the pure-Python verifier against an independent implementation, when one happens to be installed (test-only)"""

    def test_rejects_malformed_signatures_and_keys(self):
        pt = PB._G
        self.assertFalse(PB.p256_verify(pt, b"m", b"\x00" * 64))
        self.assertFalse(PB.p256_verify(pt, b"m", b"\x01" * 63))
        n = PB._N.to_bytes(32, "big")
        self.assertFalse(PB.p256_verify(pt, b"m", n + n))
        with self.assertRaises(ValueError):
            PB.parse_spki(PB.SPKI_PREFIX + b"\x04" + b"\x00" * 64)        # not on the curve

    def test_against_the_cryptography_package(self):
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        except ImportError:
            self.skipTest("cryptography is not installed (it is not needed by the verifier)")
        for i in range(12):
            k = ec.generate_private_key(ec.SECP256R1())
            spki = k.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            pt = PB.parse_spki(spki)
            msg = os.urandom(50 + i)
            r, s = decode_dss_signature(k.sign(msg, ec.ECDSA(hashes.SHA256())))
            sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
            self.assertTrue(PB.p256_verify(pt, msg, sig))
            self.assertFalse(PB.p256_verify(pt, msg + b"x", sig))
            bad = bytearray(sig)
            bad[i] ^= 1
            self.assertFalse(PB.p256_verify(pt, msg, bytes(bad)))


if __name__ == "__main__":
    unittest.main()
