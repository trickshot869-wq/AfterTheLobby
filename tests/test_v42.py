import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import yaml
from src.delivery import Ledger
from src.discover import CandidateItem
from src.feedback import signals
from src.stories import collect, classify, recent
from src.verify import SkipClip, select_highlight, audit_render

CFG = yaml.safe_load(Path("config.yaml").read_text(encoding="utf8"))
NOW = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
URL = "https://fortnitepost.com/article/123"
FEED = f"""<rss><channel><item><title>Veno and Rapid discuss a new trio</title>
<link>{URL}</link><description>Peterbot joins Tjino and PabloWingu on NA East.</description>
<pubDate>Mon, 14 Dec 2026 06:09:30 GMT</pubDate></item>
<item><title>Rocket League item transfer</title><link>https://fortnitepost.com/article/456</link>
<pubDate>Mon, 14 Dec 2026 06:09:30 GMT</pubDate></item></channel></rss>"""


def candidate(creator="VenoFN", title="new trio", game="fortnite"):
    return CandidateItem("id", game, game, "twitch_clip", "clip", title, "url", creator, 80, "")


def metric(lane, impressions, age=90, updated=True, creator=None):
    return dict(channel="x", lane=lane, creator=creator, age_hours=age, updated=updated,
                metrics={"impressions": impressions})


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.stories = collect(FEED, [], CFG["players"], NOW)
        self.item = candidate()
        self.lane = classify(self.item, self.stories, CFG["players"])

    def test_link_aliases_expiry_and_corrections(self):
        self.assertEqual(len(self.stories), 1)
        self.assertEqual(self.lane, "fortnite_story")
        self.assertEqual(self.item.extra["leads"][0]["players"],
                         ["pablo", "peterbot", "rapid", "tjino", "veno"])
        self.assertEqual(recent(self.stories, NOW + timedelta(days=7)), [])
        self.assertEqual(len(collect(FEED, self.stories, CFG["players"], NOW)), 1)
        self.assertFalse(collect(FEED.replace(URL, "https://example.org/123"), [], CFG["players"], NOW))

    def test_distinguish_play(self):
        self.assertEqual(classify(candidate("Bugha", "endgame"), self.stories, CFG["players"]),
                         "fortnite_play")

    def test_preference_files_and_creator_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"state").mkdir()
            (root/"state/stories.json").write_text(json.dumps(self.stories))
            (root/"state/preferences.json").write_text(json.dumps(
                dict(as_of=NOW.isoformat(), weights={"counter_strike": 1.1})))
            feed = Ledger(root, CFG, lambda: NOW)
            self.assertEqual(feed.weights["counter_strike"], 1.1)
            items = [candidate("Bugha", "solo"), candidate("pgl", "", "counter_strike"),
                     candidate("lck", "", "league_of_legends"), self.item,
                     candidate("Caedrel", "", "league_of_legends")]
            top = [c.creator for c in feed.rank(items)[:3]]
            self.assertEqual(set(top), {"Caedrel", "VenoFN", "pgl"})
            later = Ledger(root, CFG, lambda: NOW + timedelta(days=15))
            self.assertEqual((later.weights, later.leads), ({}, []))

    @patch("src.verify.duration_seconds", return_value=15)
    @patch("src.verify.review_json")
    def test_story_requires_audio_and_independent_attribution(self, review, probe):
        valid = dict(publish=True, start=0, end=15, payoff=12, visual_match=True, verified=True,
                     headline="Trio announcement", x_text="Veno confirms a new trio.",
                     verification_notes="Speaker announces the new lineup.",
                     scores=dict(impact=27, payoff=19, stakes=12, clarity=15, accuracy=10, presentation=8),
                     format="story", attributed=True, direct_audio=True, story_url=URL)
        review.return_value = valid
        draft = select_highlight(self.item, "raw", (), 25)
        self.assertEqual((draft.lane, draft.story_id), ("fortnite_story", "123"))
        for update in ({"story_url":"unknown"}, {"direct_audio":"true"}, {"attributed":False},
                       {"format":"play"}):
            review.return_value = {**valid, **update}
            with self.assertRaises(SkipClip):
                select_highlight(self.item, "raw", (), 25)
        verdict = dict(exceptional=True, resolved=True, correct_game=True, safe=True,
                       identity_supported=True, headline_supported=True, caption_supported=True,
                       context_matches=True, evidence="Clear statement by speaker", payoff=10, unsupported_claims=[],
                       direct_audio=True, speaker_verified=True, attribution_correct=True, standalone_story=True)
        review.return_value = verdict
        audit_render("render", draft)
        self.assertNotIn(URL, review.call_args.args[2])
        for field in ("direct_audio", "speaker_verified", "attribution_correct", "standalone_story"):
            review.return_value = {**verdict, field: False}
            with self.assertRaises(SkipClip):
                audit_render("render", draft)


class FeedbackTests(unittest.TestCase):
    def test_small_samples_and_unlabeled_history(self):
        self.assertFalse(signals([metric("fortnite_story", 11)]*7 + [metric(None, 9)]*200))
        self.assertFalse(signals([metric("fortnite_story", 33, 10)]*9))
        self.assertFalse(signals([metric("fortnite_play", 300, updated=False)]*10))

    def test_medians_do_not_reward_one_outlier(self):
        rows = [metric("league_of_legends", 40, creator="caedrel")]*5
        rows += [metric("fortnite_play", 1)]*4 + [metric("fortnite_play", 200000)]
        rows += [metric("fortnite_story", 30)]*3
        result = signals(rows)
        self.assertLess(result["fortnite_play"], 1)
        self.assertNotIn("fortnite_story", result)
        self.assertIn("creator:caedrel", result)
        self.assertTrue(all(0.85 <= x <= 1.15 for x in result.values()))
