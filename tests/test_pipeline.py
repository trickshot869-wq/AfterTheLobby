"""Offline verification tests for After the Lobby pipeline (ffmpeg, Pillow, Buffer GraphQL)."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from src.discover import load_seen_ids, save_seen_ids
from src.edit_media import render_meme_card, render_vertical_reel
from src.publish_buffer import build_create_post_payload


class PipelineTests(unittest.TestCase):
    def test_seen_ids_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "posted.json"
            save_seen_ids(p, {"twitch:abc", "reddit:123"})
            self.assertEqual(load_seen_ids(p), {"twitch:abc", "reddit:123"})

    def test_buffer_video_payload(self) -> None:
        mutation, variables = build_create_post_payload(
            channel_id="chan_123",
            text="INSANE 1v4 clutch at the Major!",
            media_url="https://res.cloudinary.com/demo/video/upload/clip.mp4",
            media_type="video",
            save_to_draft=True,
        )
        self.assertIn("createPost", mutation)
        inp = variables["input"]
        self.assertEqual(inp["channelId"], "chan_123")
        self.assertTrue(inp["saveToDraft"])
        self.assertEqual(inp["assets"][0]["video"]["url"], "https://res.cloudinary.com/demo/video/upload/clip.mp4")

    def test_render_meme_card(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "card.png"
            render_meme_card(out, "League of Legends", "When your jungler smites cannon", "Via r/LeagueOfMemes")
            self.assertTrue(out.exists())
            with Image.open(out) as im:
                self.assertEqual(im.size, (1080, 1080))

    def test_render_vertical_reel_ffmpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "sample_16x9.mp4"
            out = Path(tmp) / "reel_9x16.mp4"
            # Generate a 1-second 1280x720 synthetic test clip
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=1:size=1280x720:rate=30",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(raw),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            render_vertical_reel(raw, out, "Zeka 1v3 Outplay in Game 5", "@afterthelobbygg", max_duration=5)
            self.assertTrue(out.exists())
            probe = subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height",
                    "-of",
                    "csv=s=x:p=0",
                    str(out),
                ],
                text=True,
            ).strip()
            self.assertEqual(probe, "1080x1920")


if __name__ == "__main__":
    unittest.main()
