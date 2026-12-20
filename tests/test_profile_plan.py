"""Offline tests for scripts/profile_plan.py. Run: python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import profile_plan as pp  # noqa: E402


def repo(name, **kw):
    base = {"name": name, "private": False, "fork": False, "archived": False, "description": f"{name} does a thing.", "homepage": "", "pushed_at": "2026-01-01T00:00:00Z"}
    return {**base, **kw}


class PlanTests(unittest.TestCase):
    def test_listed_pins_first_and_ineligible_dropped(self):
        repos = [repo("a"), repo("b", private=True), repo("c", archived=True), repo("d", description=""), repo("e"), repo("f", fork=True)]
        plan = pp.build_plan({"bio": "Hi.", "pins": ["a", "b", "c", "d", "e"]}, repos)
        self.assertEqual(plan["pins"], ["a", "e"])

    def test_tops_up_with_newest_public_repos_up_to_six(self):
        repos = [repo(f"r{i}", pushed_at=f"2026-01-{10 + i}T00:00:00Z") for i in range(8)] + [repo("Dinusanth12"), repo("code-sync")]
        plan = pp.build_plan({"bio": "Hi.", "pins": ["r0"]}, repos)
        self.assertEqual(plan["pins"], ["r0", "r7", "r6", "r5", "r4", "r3"])

    def test_bio_whitespace_is_normalised(self):
        self.assertEqual(pp.build_plan({"bio": "  two\n words ", "pins": []}, [])["bio"], "two words")

    def test_key_ignores_pin_order(self):
        a = {"bio": "x", "pins": ["one", "two"]}
        b = {"bio": "x", "pins": ["two", "one"]}
        self.assertTrue(pp.same(a, b))
        self.assertFalse(pp.same(a, {"bio": "y", "pins": ["one", "two"]}))

    def test_encode_decode_round_trip(self):
        plan = {"bio": "A bio with | a pipe.", "pins": ["x"]}
        got = pp.decode("text\n" + pp.encode(plan))
        self.assertEqual(got["bio"], plan["bio"])
        self.assertEqual(got["key"], pp.plan_key(plan))
        self.assertIsNone(pp.decode("no marker"))


class CheckTests(unittest.TestCase):
    def run_check(self, bio, repos=None, status=lambda url: 200):
        repos = repos or [repo("a", homepage="https://example.org/a/")]
        plan = {"bio": bio, "pins": [r["name"] for r in repos]}
        return pp.check(plan, repos, {"pins": plan["pins"]}, status=status)

    def test_clean_plan_passes(self):
        problems, passed = self.run_check("I build tools that run themselves.")
        self.assertEqual(problems, [])
        self.assertTrue(any("Homepages answer: a 200" in p for p in passed))

    def test_bio_limits(self):
        self.assertTrue(self.run_check("x" * 161)[0])
        self.assertEqual(self.run_check("x" * 160)[0], [])
        self.assertTrue(self.run_check("")[0])

    def test_bio_text_rules(self):
        for bad in ["Builder — of things", "Builder - of things", "Student at @McMaster", "Passionate builder", "two  spaces"]:
            self.assertTrue(self.run_check(bad)[0], bad)
        self.assertEqual(self.run_check("Order-book lab and a co-op job radar.")[0], [], "hyphenated words are fine")

    def test_broken_homepage_blocks(self):
        problems, _ = self.run_check("Fine bio.", status=lambda url: 404)
        self.assertTrue(any("answered 404" in p for p in problems))
        problems, _ = self.run_check("Fine bio.", status=lambda url: 0)
        self.assertTrue(any("answered nothing" in p for p in problems))

    def test_dirty_description_blocks(self):
        problems, _ = self.run_check("Fine bio.", repos=[repo("a", description="Synced from x - see site")])
        self.assertTrue(any("a's description" in p for p in problems))


class ProposeTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.issues = {"open": [], "skipped": []}

        def fake(method, path, body=None, token=None):
            self.calls.append((method, path, body))
            if method == "GET" and "state=open" in path:
                return 200, self.issues["open"]
            if method == "GET" and "skipped" in path:
                return 200, self.issues["skipped"]
            if method == "POST" and path.endswith("/issues"):
                return 201, {"number": 9, "html_url": "https://github.com/x/y/issues/9"}
            return 200, {}

        self.real, pp.api = pp.api, fake
        self.plan = {"bio": "New bio.", "pins": ["a", "b"]}
        self.live = {"bio": "Old bio.", "pins": ["c"]}

    def tearDown(self):
        pp.api = self.real

    def test_opens_one_issue_that_mentions_the_owner(self):
        self.assertEqual(pp.propose(self.plan, self.live, ["ok"], "t", log=lambda *_: None), "opened")
        made = [c for c in self.calls if c[0] == "POST" and c[1].endswith("/issues")][0][2]
        self.assertIn("@Dinusanth12", made["body"])
        self.assertIn(pp.LABEL, made["labels"])
        self.assertEqual(pp.decode(made["body"])["key"], pp.plan_key(self.plan))

    def test_waits_when_the_same_plan_is_open(self):
        self.issues["open"] = [{"number": 3, "body": pp.encode(self.plan)}]
        self.assertEqual(pp.propose(self.plan, self.live, [], "t", log=lambda *_: None), "waiting")

    def test_a_changed_plan_resets_the_answer(self):
        self.issues["open"] = [{"number": 3, "body": pp.encode({"bio": "Older.", "pins": ["a"]})}]
        self.assertEqual(pp.propose(self.plan, self.live, [], "t", log=lambda *_: None), "updated")
        comment = [c for c in self.calls if c[1].endswith("/issues/3/comments")][0][2]["body"]
        self.assertIn(pp.REV_MARK, comment)

    def test_never_reproposes_a_declined_plan(self):
        self.issues["skipped"] = [{"number": 2, "body": pp.encode(self.plan)}]
        self.assertEqual(pp.propose(self.plan, self.live, [], "t", log=lambda *_: None), "declined")

    def test_closes_the_issue_once_live_matches(self):
        self.issues["open"] = [{"number": 4, "body": pp.encode(self.plan)}]
        self.assertEqual(pp.propose(self.plan, dict(self.plan), [], "t", log=lambda *_: None), "live")
        self.assertTrue(any(c[0] == "PATCH" and c[1].endswith("/issues/4") for c in self.calls))


if __name__ == "__main__":
    unittest.main()
