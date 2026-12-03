"""CLI entrypoint for the After the Lobby $0 automation pipeline."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import yaml

from src.discover import discover_all, load_seen_ids, save_seen_ids
from src.edit_media import download_clip, render_meme_card, render_vertical_reel
from src.host_media import upload_media
from src.publish_buffer import create_post, list_channels
from src.verify import (
    draft_and_verify_with_gemini,
    fetch_liquipedia_recent_changes,
    fetch_pandascore_matches,
)

ROOT = Path(__file__).resolve().parent.parent


def run_pipeline(dry_run: bool = False) -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state_path = ROOT / "state" / "posted.json"
    seen_ids = load_seen_ids(state_path)

    candidates = discover_all(config, seen_ids)
    if not candidates:
        print("No new candidates found in this window.")
        return

    pub_cfg = config.get("publishing", {})
    save_to_draft = bool(pub_cfg.get("save_to_draft", True))
    max_x = int(pub_cfg.get("max_posts_per_run_x", 2))
    max_ig = int(pub_cfg.get("max_posts_per_run_ig", 1))
    watermark = config.get("brand", {}).get("watermark_text", "@afterthelobbygg")

    x_channel = os.getenv("BUFFER_X_CHANNEL_ID", "").strip()
    ig_channel = os.getenv("BUFFER_IG_CHANNEL_ID", "").strip()

    x_count = 0
    ig_count = 0
    work_dir = ROOT / "tmp_media"

    # Cache per-game context so we don't repeat API calls
    context_cache: dict[str, tuple[list, list]] = {}

    for cand in candidates:
        if x_count >= max_x and ig_count >= max_ig:
            break

        if cand.game_key not in context_cache:
            gcfg = config["games"][cand.game_key]
            matches = fetch_pandascore_matches(gcfg.get("pandascore_slug"))
            wiki = fetch_liquipedia_recent_changes(gcfg.get("liquipedia_wiki"))
            context_cache[cand.game_key] = (matches, wiki)

        matches, wiki = context_cache[cand.game_key]
        draft = draft_and_verify_with_gemini(cand, matches, wiki, brand_handle=watermark)

        media_file: Path | None = None
        media_type: str | None = None
        slug = cand.item_id.replace(":", "_")

        if cand.kind == "clip":
            raw_clip = download_clip(cand.url, work_dir / "raw", slug)
            media_file = render_vertical_reel(
                raw_clip, work_dir / "rendered" / f"{slug}_reel.mp4", draft.headline, watermark
            )
            media_type = "video"
        else:
            media_file = render_meme_card(
                work_dir / "rendered" / f"{slug}_card.png",
                cand.game_label,
                draft.headline,
                f"Via {cand.creator}",
                watermark,
            )
            media_type = "image"

        if dry_run:
            print(
                json.dumps(
                    {
                        "item_id": cand.item_id,
                        "verified": draft.verified,
                        "notes": draft.verification_notes,
                        "x_text": draft.x_text,
                        "ig_caption": draft.ig_caption,
                        "rendered_file": str(media_file),
                    },
                    indent=2,
                )
            )
            x_count += 1
            ig_count += 1
            continue

        public_url = upload_media(media_file, resource_type=media_type or "image")

        # Force draft mode if AI verification flagged uncertainty
        effective_draft = save_to_draft or (not draft.verified)

        if x_channel and x_count < max_x:
            res = create_post(x_channel, draft.x_text, public_url, media_type, effective_draft)
            print("Buffer X result:", res)
            x_count += 1

        if ig_channel and ig_count < max_ig:
            res = create_post(
                ig_channel,
                draft.ig_caption,
                public_url,
                media_type,
                effective_draft,
                is_instagram=True,
            )
            print("Buffer IG result:", res)
            ig_count += 1

        seen_ids.add(cand.item_id)

    if not dry_run:
        save_seen_ids(state_path, seen_ids)


def main() -> None:
    parser = argparse.ArgumentParser(description="After the Lobby esports automation pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Do not upload or publish to Buffer")
    parser.add_argument("--list-channels", action="store_true", help="Print connected Buffer channels")
    args = parser.parse_args()

    if args.list_channels:
        print(json.dumps(list_channels(), indent=2))
        return

    run_pipeline(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
