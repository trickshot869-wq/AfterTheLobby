import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import requests
import yaml

from src import main, results_bot
from src.delivery import Ledger, receipt_key
from src.discover import CandidateItem
from src.engagement import snapshot, summarize
from src.publish_buffer import create_post
from src.verify import checked_draft, select_highlight, audit_render, SkipClip


def clip(game="fortnite", creator="Clix"):
    return CandidateItem("twitch:abc", game, game, "twitch_clip", "clip", "a", "url",
                         creator, 123, "2026-12-12T10:00:00Z", "vod:clix:23:2")


def copy():
    return dict(format="play", headline="Last second save", x_text="Clix resets the wall just in time.",
                ig_caption="Watch the reset. #Fortnite", visual_match=True, verified=True,
                verification_notes="0:04 wall is reset")


def response(status):
    return {"createPost": {"post": {"id": "private-id", "status": status}}}


class V4Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copy(main.ROOT / "config.yaml", self.root)
        self.cfg = yaml.safe_load((self.root / "config.yaml").read_text(encoding="utf8"))
        self.now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        self.ledger = Ledger(self.root, self.cfg, lambda: self.now)
        self.enterContext(patch.dict(os.environ, BUFFER_X_CHANNEL_ID="x", BUFFER_IG_CHANNEL_ID="ig",
                                     GEMINI_API_KEY="offline"))
        self.gql = self.enterContext(patch("src.publish_buffer._graphql"))
        self.gql.return_value = response("sending")

    def send(self, item="a", game="fortnite", creator="Clix"):
        return self.ledger.submit("x", "chan", item, game, "clip", "body", "url",
                                  "video", False, creator)

    def test_shared_spacing_and_persistence(self):
        self.assertTrue(self.send())
        self.assertNotIn("private-id", self.ledger.path.read_text())
        other = Ledger(self.root, self.cfg, lambda: self.now)
        self.assertTrue(other.has("a", "x"))
        self.assertFalse(other.available("x", "result"))
        self.now += timedelta(minutes=45)
        self.assertTrue(other.available("x", "result"))
        self.assertFalse(self.send())

    def test_caps_and_eastern_midnight(self):
        self.now = datetime(2026, 12, 13, 4, 10, tzinfo=timezone.utc)
        self.ledger.cfg["x_clip_max"] = 1
        self.send()
        self.now += timedelta(minutes=46)
        self.assertFalse(self.ledger.available("x", "clip"))
        self.assertTrue(self.ledger.available("x", "result"))
        self.now += timedelta(minutes=4)
        self.assertTrue(self.ledger.available("x", "clip"))
        self.ledger.cfg["monthly_submission_limit"] = 1
        self.assertFalse(self.ledger.available("x", "result"))

    def test_release_slots_across_the_day(self):
        self.now = datetime(2026, 12, 13, 5, tzinfo=timezone.utc)
        self.send()
        self.now += timedelta(minutes=60)
        self.assertFalse(self.ledger.available("x", "clip"))
        self.now += timedelta(hours=11)
        self.assertTrue(self.ledger.available("x", "clip"))

    def test_mix_and_streak(self):
        self.ledger.cfg.update(x_clip_max=12, x_daily_max=18)
        self.send("1", "counter_strike", "pgl")
        self.now += timedelta(hours=1)
        self.send("2", "counter_strike", "pgl")
        ranked = self.ledger.rank([clip("counter_strike", "PGL"), clip("league_of_legends"), clip()])
        self.assertEqual([c.game_key for c in ranked], ["league_of_legends", "fortnite"])

    def test_rejection_and_ambiguous_timeout(self):
        self.ledger.cfg.update(x_clip_max=12)
        self.gql.return_value = {"createPost": {"message": "rejected"}}
        self.assertFalse(self.send())
        self.assertFalse(self.ledger.has("a", "x"))
        self.gql.side_effect = requests.Timeout()
        self.assertFalse(self.send())
        self.assertTrue(self.ledger.has("a", "x"))
        self.assertEqual(self.ledger.rows[-1]["status"], "unknown")

    def test_invalid_receipts(self):
        for result in [response("error"), response("draft"), {"createPost": {"post": {}}}]:
            self.gql.return_value = result
            with self.assertRaises(RuntimeError):
                create_post("x", "caption", save_to_draft=False)

    def test_video_required_and_literal_booleans(self):
        self.assertTrue(checked_draft(clip(), copy(), True, ()).verified)
        self.assertFalse(checked_draft(clip(), copy(), False, ()).verified)
        for key in ["verified", "visual_match"]:
            self.assertFalse(checked_draft(clip(), {**copy(), key: "false"}, True, ()).verified)

    def test_editorial_filters(self):
        for bad in ["Bro thinks he's him", "via twitch.tv/test", "Go https://t.co/a", "😭😭"]:
            with self.assertRaises(ValueError):
                checked_draft(clip(), dict(copy(), x_text=bad), True, ())
        with self.assertRaises(ValueError):
            checked_draft(clip(), copy(), True, ("clix resets the",))

    @patch("src.verify.requests.post")
    def test_real_preview_and_mock_review(self, post):
        path = self.root / "sample.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=15",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "6", "-c:v", "libx264",
                        "-c:a", "aac", str(path)], check=True)
        post.return_value.json.return_value = {"candidates": [{"content": {"parts": [
            {"text": json.dumps(dict(copy(), publish=True, start=0, end=6, payoff=4,scores=dict(impact=30,payoff=19,stakes=14,clarity=14,presentation=9,accuracy=10)))}]}}]}
        draft = select_highlight(clip(), path, (), 25)
        self.assertTrue(draft.verified)
        self.assertTrue(draft.x_text.endswith("Via Clix"))
        data = post.call_args.kwargs["json"]["contents"][0]["parts"][0]["inlineData"]
        self.assertEqual(data["mimeType"], "video/mp4")
        preview = self.root / "probe.mp4"
        preview.write_bytes(base64.b64decode(data["data"]))
        streams = json.loads(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(preview)]))["streams"]
        self.assertEqual({s["codec_type"] for s in streams}, {"video", "audio"})
        self.assertLessEqual(float(streams[0]["duration"]), 6.05)

    def setup_clip(self):
        self.enterContext(patch.object(main, "ROOT", self.root))
        for fn in ("audit_render",
                   "download_clip", "render_vertical_reel"):
            self.enterContext(patch.object(main, fn))
        self.enterContext(patch.object(main, "discover_all", return_value=[clip()]))
        self.enterContext(patch.object(main, "select_highlight",
                                       return_value=checked_draft(clip(), copy(), True, ())))
        return self.enterContext(patch.object(main, "upload_media", return_value="https://example.org/a"))

    def test_quality_rejections_never_upload_or_submit(self):
        upload = self.setup_clip()
        with patch.object(main, "audit_render", side_effect=SkipClip("wrong context")):
            main.run_pipeline()
        upload.assert_not_called()
        self.gql.assert_not_called()
        self.assertFalse(self.ledger.path.exists())

    def test_rejection_cached_and_preview_read_only(self):
        from src.discover import review_key
        self.setup_clip()
        path = self.root / "state" / "reviewed.json"
        with patch.object(main, "select_highlight", side_effect=SkipClip("editor: routine")):
            main.run_pipeline(True)
            self.assertFalse(path.exists())
            main.run_pipeline()
        self.assertIn(review_key(clip().item_id), json.loads(path.read_text()))
        self.gql.assert_not_called()

    def test_low_view_fallback_only_for_curated_sources_and_thin_pool(self):
        from src.discover import discover_all
        cfg = dict(self.cfg, games={"league_of_legends":self.cfg["games"]["league_of_legends"]})
        clips = [clip("league_of_legends",name) for name in ["Caedrel","other","lck","lec","riotgames"]]
        for i, c in enumerate(clips):
            c.score = 4 if i < 2 else 12
            c.item_id = c.play_key = str(i)
        with patch("src.discover.fetch_twitch_clips",return_value=clips[:2]) as fetch:
            self.assertEqual(discover_all(cfg,{}),[clips[0]])
            self.assertEqual(fetch.call_args.kwargs["min_views"],3)
        with patch("src.discover.fetch_twitch_clips",return_value=list(clips)):
            self.assertEqual(discover_all(cfg,{}),clips[2:])

    def test_one_word_title_does_not_blacklist_future_stories(self):
        from src.discover import is_similar_title
        self.assertFalse(is_similar_title("Fortnite roster swap", ["Fortnite"]))
        self.assertTrue(is_similar_title("Fortnite roster swap", ["Fortnite roster swap!"]))

    def test_passed_over_angle_does_not_hide_other_clips(self):
        from src.discover import discover_all, review_key
        a,b = clip(),clip()
        b.item_id = "second"
        cfg = dict(self.cfg, games={"fortnite":self.cfg["games"]["fortnite"]})
        with patch("src.discover.fetch_twitch_clips",return_value=[a,b]):
            self.assertEqual(discover_all(cfg, {"reviewed":{review_key(a.item_id):1}}),[b])

    @patch("src.verify.duration_seconds", return_value=30)
    @patch("src.verify.review_json")
    def test_joke_can_qualify_without_match_stakes(self, review, probe):
        scores = dict(impact=22, payoff=17, stakes=5, clarity=14, presentation=9, accuracy=10)
        sample = dict(copy(), headline="The timing", x_text="He called it safe just as the gank arrived.",
                      publish=True, scores=scores, start=1, end=13, payoff=11)
        review.return_value = sample
        self.assertEqual(select_highlight(clip("league_of_legends","Caedrel"),"video",(),25).quality,77)
        with self.assertRaises(SkipClip):
            select_highlight(clip(),"video",(),25)
        scores["accuracy"] = 9
        with self.assertRaises(SkipClip):
            select_highlight(clip("league_of_legends","Caedrel"),"video",(),25)

    def test_two_total_even_with_a_result(self):
        self.send()
        self.now += timedelta(hours=6)
        self.assertTrue(self.ledger.submit("x", "chan", "final", "counter_strike", "result",
                                           "final", "url", "image", False))
        self.now += timedelta(hours=1)
        self.assertFalse(self.ledger.available("x", "clip"))
        self.assertFalse(self.ledger.available("x", "result"))

    @patch("src.verify.duration_seconds", return_value=60)
    @patch("src.verify.review_json")
    def test_late_payoff_and_quality_floors(self, review, probe):
        ratings = dict(impact=30, payoff=20, stakes=15, clarity=15, presentation=10, accuracy=10)
        data = dict(copy(), publish=True, scores=ratings, start=37, end=55, payoff=53)
        review.return_value = data
        chosen = select_highlight(clip(), "video", (), 25)
        self.assertEqual((chosen.start, chosen.end), (37, 55))
        for changes in (dict(payoff=56), dict(start=0), dict(scores=dict(ratings, accuracy=9)),
                        dict(scores=dict(ratings, impact=23)), dict(verified="true"),
                        dict(x_text="The player builds a wall."), dict(publish=False)):
            review.return_value = dict(data, **changes)
            with self.assertRaises(SkipClip):
                select_highlight(clip(), "video", (), 25)

    @patch("src.verify.duration_seconds", return_value=12)
    @patch("src.verify.review_json")
    def test_independent_caption_veto(self, review, probe):
        draft = checked_draft(clip(), copy(), True, ())
        draft.end = 12
        fields = ["exceptional", "resolved", "correct_game", "safe", "identity_supported",
                  "headline_supported", "caption_supported", "context_matches"]
        verdict = dict(dict.fromkeys(fields, True), payoff=10, evidence="At 10s the score changes", unsupported_claims=[])
        review.return_value = verdict
        audit_render("export", draft)
        original = draft.x_text
        for wrong in ("CS2 defuse", "Clix wins with 20 eliminations"):
            draft.x_text = wrong
            with self.assertRaises(SkipClip):
                audit_render("export", draft)
        draft.x_text = original
        for claims in (None, ["Unknown player"]):
            review.return_value = dict(verdict, unsupported_claims=claims)
            with self.assertRaises(SkipClip):
                audit_render("export", draft)
        for key in fields:
            for invalid in (False, "true", None):
                review.return_value = {**verdict, key: invalid}
                with self.assertRaises(SkipClip):
                    audit_render("export", draft)

    def test_wrong_game_rejected_before_model_review(self):
        draft = checked_draft(clip("counter_strike", "PGL"), copy(), True, ())
        draft.headline = "CS2 clutch"
        draft.x_text = "Clix wins a Fortnite match with 20 eliminations."
        with self.assertRaisesRegex(SkipClip, "copy refers to another game"):
            audit_render(None, draft)

    def test_dry_run_is_read_only(self):
        upload = self.setup_clip()
        main.run_pipeline(True)
        upload.assert_not_called()
        self.gql.assert_not_called()
        self.assertFalse(self.ledger.path.exists())

    def enable_ig(self):
        self.cfg["publishing"]["instagram_enabled"] = True
        (self.root / "config.yaml").write_text(yaml.safe_dump(self.cfg), encoding="utf8")

    def test_paused_ig_even_when_secret_present(self):
        self.setup_clip()
        self.gql.return_value = response("sent")
        main.run_pipeline()
        self.gql.assert_called_once()
        self.assertEqual(self.gql.call_args.args[1]["input"]["channelId"], "x")

    def test_instagram_draft_and_partial_clip_failure(self):
        self.enable_ig()
        self.setup_clip()
        self.gql.side_effect = [response("sent"), requests.Timeout()]
        with self.assertRaises(RuntimeError):
            main.run_pipeline()
        modes = [call.args[1]["input"]["saveToDraft"] for call in self.gql.call_args_list]
        self.assertEqual(modes, [False, True])
        self.assertIn("twitch:abc", (self.root / "state/posted.json").read_text())

    def test_result_partial_success_and_retry(self):
        self.enable_ig()
        self.enterContext(patch.object(results_bot, "ROOT", self.root))
        match = dict(id=123, tournament={"tier":"s"}, status="finished", end_at=datetime.now(timezone.utc).isoformat(),
                     opponents=[{"opponent": {"id": i, "name": str(i)}} for i in [1, 2]],
                     results=[{"team_id": 1, "score": 2}, {"team_id": 2, "score": 1}])
        stale = dict(match, id=1, end_at="2020-01-01T10:00:00Z")
        self.enterContext(patch.object(results_bot, "fetch_recent_finished_matches",
                                       side_effect=lambda slug: [stale, match] if slug == "csgo" else []))
        self.enterContext(patch.object(results_bot, "upload_media", return_value="url"))
        self.gql.side_effect = [response("sending"), response("error"), response("draft")]
        with self.assertRaises(RuntimeError):
            results_bot.run_results_bot()
        path = self.root / "state/results_posted.json"
        self.assertFalse(path.exists())
        results_bot.run_results_bot()
        self.assertEqual(json.loads(path.read_text())["match_ids"], ["counter_strike:123"])
        self.assertEqual([c.args[1]["input"]["channelId"] for c in self.gql.call_args_list],
                         ["x", "ig", "ig"])

    @patch("src.engagement._graphql")
    def test_metrics_and_missing_values(self, query):
        sent = (datetime.now(timezone.utc) - timedelta(hours=90)).isoformat()
        node = dict(id="abc", sentAt=sent, text="test", metricsUpdatedAt=sent,
                    metrics=[dict(type="reach", value=0)])
        query.side_effect = [{"account": {"organizations": [{"id": "org"}]}},
                             {"channels": [{"id": "x"}]},
                             {"posts": {"edges": [{"node": node}], "pageInfo": {"hasNextPage": False}}}]
        rows = list(snapshot([{"game": "fortnite", "receipt": receipt_key("abc")}]))
        self.assertEqual(rows[0]["game"], "fortnite")
        self.assertEqual(summarize(rows)[0]["medians"], {"reach": {"median": 0, "n": 1}})
