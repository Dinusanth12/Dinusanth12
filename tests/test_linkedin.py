import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import linkedin_draft as ld  # noqa: E402
import linkedin_post as lp  # noqa: E402

NOW = datetime(2026, 12, 22, 14, 17, tzinfo=timezone.utc)


def repo(name, pushed="2026-12-19T00:00:00Z", desc="Does a useful thing.", home="", topics=(), lang="Python", **kw):
    r = {"name": name, "description": desc, "homepage": home, "pushed_at": pushed, "topics": list(topics),
         "language": lang, "html_url": f"https://github.com/Dinusanth12/{name}", "private": False,
         "fork": False, "archived": False}
    r.update(kw)
    return r


README = """# Market Events Lab
<!-- RESULTS:START -->
_Auto-generated._

### Which months each name beats the market

- 156 ticker-by-month tests: 5 clear p < 0.05.
- Still standing: **PLNT in Nov**, +10.6% vs the S&P 500.

![Which months](docs/img/seasonality_heatmap.png)

### Black Friday and Boxing Day

- US retailers, 114 ticker-years: no different from an ordinary week.

![BF](docs/img/holiday.png)
<!-- RESULTS:END -->
"""


class DraftTests(unittest.TestCase):
    def test_launch_first_newest_repo_with_live_page(self):
        repos = [repo("old-tool", pushed="2026-01-01T00:00:00Z"),
                 repo("options-lab", home="https://dinusanth12.github.io/options-lab/", topics=["options"], lang="JavaScript")]
        d = ld.next_draft({"done": {}, "last": None}, repos, README, lambda n: n == "options-lab", when=NOW)
        self.assertEqual(d["id"], "launch-options-lab")
        self.assertEqual(d["shot_url"], "https://dinusanth12.github.io/options-lab/")
        self.assertIn("I built Options Lab. Does a useful thing.", d["text"])
        self.assertIn("https://dinusanth12.github.io/projects/options-lab/", d["text"])
        self.assertIn("#Options #JavaScript", d["text"])

    def test_skips_private_forks_listed_and_done(self):
        repos = [repo("secret", private=True), repo("forked", fork=True), repo("spotify"), repo("dinusanth12.github.io"),
                 repo("nodesc", desc=""), repo("posted")]
        state = {"done": {"launch-posted": {"result": "posted"}}, "last": None}
        d = ld.next_draft(state, repos, "", lambda n: False, when=NOW)
        self.assertIsNone(d)

    def test_waits_out_the_gap(self):
        state = {"done": {}, "last": {"id": "x", "kind": "launch", "at": (NOW - timedelta(days=3)).isoformat()}}
        self.assertIsNone(ld.next_draft(state, [repo("a")], README, lambda n: False, when=NOW))

    def test_alternates_to_an_insight_after_a_launch(self):
        state = {"done": {}, "last": {"id": "x", "kind": "launch", "at": (NOW - timedelta(days=7)).isoformat()}}
        d = ld.next_draft(state, [repo("a")], README, lambda n: False, when=NOW)
        self.assertEqual(d["kind"], "insight")
        self.assertEqual(d["id"], "insight-which-months-each-name-beats-the-market")
        self.assertTrue(d["card_url"].endswith("/market-events-lab/main/docs/img/seasonality_heatmap.png"))
        self.assertIn("Still standing: PLNT in Nov", d["text"])
        self.assertNotIn("**", d["text"])

    def test_results_parsing(self):
        secs = ld.results_sections(README)
        self.assertEqual([s[0] for s in secs], ["Which months each name beats the market", "Black Friday and Boxing Day"])
        self.assertEqual(secs[1][2], "docs/img/holiday.png")
        self.assertEqual(ld.results_sections("no markers"), [])

    def test_draft_text_has_no_dashes_as_punctuation(self):
        d = ld.next_draft({"done": {}, "last": None}, [repo("job-radar", desc="Watches job boards")], README,
                          lambda n: True, when=NOW)
        for bad in ("—", "–", " - "):
            self.assertNotIn(bad, d["text"])
        self.assertLessEqual(len(d["text"]), ld.MAX_CHARS)


def event(body="yes", login="Dinusanth12", labels=("linkedin-post",), opener="github-actions[bot]", state="open",
          marker="<!-- linkedin-draft:launch-options-lab -->"):
    return {"issue": {"number": 4, "state": state, "labels": [{"name": n} for n in labels],
                      "user": {"login": opener}, "body": "text\n\n" + marker},
            "comment": {"body": body, "user": {"login": login}}}


class PostTests(unittest.TestCase):
    def test_owner_yes_and_phone_yes(self):
        self.assertEqual(lp.decide(event("yes")), ("launch-options-lab", "yes"))
        self.assertEqual(lp.decide(event("yes (tapped Yes on the phone through ARC)")), ("launch-options-lab", "yes"))
        self.assertEqual(lp.decide(event("No thanks")), ("launch-options-lab", "no"))

    def test_ignores_everyone_and_everything_else(self):
        self.assertIsNone(lp.decide(event(login="someone"))[0])
        self.assertIsNone(lp.decide(event(labels=("bug",)))[0])
        self.assertIsNone(lp.decide(event(opener="someone"))[0])
        self.assertIsNone(lp.decide(event(state="closed"))[0])
        self.assertIsNone(lp.decide(event(body="maybe later"))[0])
        self.assertIsNone(lp.decide(event(marker=""))[0])
        self.assertIsNone(lp.decide(event(body=""))[0])

    def test_little_text_escapes_and_keeps_hashtags(self):
        out = lp.little_text("Sharpe (risk) at 1.2 * 3 #QuantFinance #Python see a_b")
        self.assertIn("Sharpe \\(risk\\) at 1.2 \\* 3", out)
        self.assertIn("{hashtag|\\#|QuantFinance} {hashtag|\\#|Python}", out)
        self.assertIn("a\\_b", out)

    def test_version_is_two_months_back_unless_set(self):
        os.environ.pop("LINKEDIN_VERSION", None)
        self.assertEqual(lp.li_version(datetime(2026, 12, 22)), "202610")
        self.assertEqual(lp.li_version(datetime(2027, 1, 5)), "202611")
        os.environ["LINKEDIN_VERSION"] = "202609"
        try:
            self.assertEqual(lp.li_version(datetime(2026, 12, 22)), "202609")
        finally:
            os.environ.pop("LINKEDIN_VERSION")


if __name__ == "__main__":
    unittest.main()
