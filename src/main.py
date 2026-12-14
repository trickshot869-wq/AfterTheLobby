"""CLI entrypoint for the After the Lobby $0 automation pipeline."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import yaml

from src.discover import discover_all, load_state, save_state
from src.edit_media import download_clip, render_meme_card, render_vertical_reel
from src.host_media import upload_media
from src.publish_buffer import list_channels
from src.delivery import Ledger, instagram_channel
from src.verify import opener
from src.verify import (
    draft_and_verify_with_gemini,
    fetch_liquipedia_recent_changes,
    fetch_pandascore_matches,
)

ROOT = Path(__file__).resolve().parent.parent


def run_pipeline(dry_run: bool = False) -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state_path = ROOT / "state" / "posted.json"
    state = load_state(state_path)

    cfg = config["publishing"]
    ledger = Ledger(ROOT, config)
    channels = {"x": os.getenv("BUFFER_X_CHANNEL_ID", "").strip(), "ig": instagram_channel(config)}
    available = [k for k, channel in channels.items() if channel and ledger.available(k, "clip")]
    if not dry_run and not any(channels.values()):
        raise ValueError("Missing Buffer channel IDs")
    if not dry_run and not available:
        print("No clip slots or channels available.")
        return

    discovered = discover_all(config, state)
    candidates = ledger.rank(discovered)
    if dry_run and not candidates:
        candidates = discovered
    watermark = config["brand"]["watermark_text"]
    work_dir = ROOT / "tmp_media"
    context_cache = {}
    recent = tuple(r["opener"] for r in ledger.recent()[-12:])
    attempts = 0
    for cand in candidates:
        if attempts >= cfg["max_candidates_per_run"]:
            break
        if any(ledger.has(cand.item_id, k) for k in channels):
            continue
        if attempts:
            time.sleep(6)
        attempts += 1
        try:
            slug = cand.item_id.replace(":", "_")
            video = download_clip(cand.url, work_dir / "raw", slug) if cand.kind == "clip" else None
            if cand.game_key not in context_cache:
                game = config["games"][cand.game_key]
                context_cache[cand.game_key] = (
                    fetch_pandascore_matches(game.get("pandascore_slug")),
                    fetch_liquipedia_recent_changes(game.get("liquipedia_wiki")),
                )
            draft = draft_and_verify_with_gemini(
                cand, *context_cache[cand.game_key], brand_handle=watermark, video=video,
                duration=cfg["max_duration"], recent=recent,
            )
            if video:
                media_file = render_vertical_reel(
                    video, work_dir / "rendered" / f"{slug}_reel.mp4",
                    draft.headline, watermark, max_duration=cfg["max_duration"],
                )
                media_type = "video"
            else:
                media_file = render_meme_card(
                    work_dir / "rendered" / f"{slug}_card.png", cand.game_label,
                    draft.headline, f"Via {cand.creator}", watermark,
                )
                media_type = "image"
            if dry_run:
                print(json.dumps(dict(item=cand.item_id, verified=draft.verified,
                                      game=cand.game_label, file=str(media_file))))
                return
            public_url = upload_media(media_file, resource_type=media_type)
        except Exception as exc:
            print(f"Skipping {cand.item_id}: {type(exc).__name__}")
            continue

        # Never submit another candidate after a mutation, even on an ambiguous timeout.
        saved = False
        failed = []
        for k in available:
            to_draft = k == "ig" or not cfg["x_auto_publish"] or not draft.verified
            ok = ledger.submit(k, channels[k], cand.item_id, cand.game_key, "clip",
                               draft.x_text if k == "x" else draft.ig_caption,
                               public_url, media_type, to_draft, cand.creator, opener(draft.x_text))
            if not ok:
                failed.append(k)
            if not saved and ledger.has(cand.item_id, k):
                state["seen_ids"].append(cand.item_id)
                if cand.play_key:
                    state["seen_play_keys"].append(cand.play_key)
                state["recent_titles"].append(cand.title)
                save_state(state_path, state)
                saved = True
        if failed:
            raise RuntimeError(f"Check Buffer receipts for {failed}")
        return
    if attempts:
        raise RuntimeError("No reviewed candidate passed. Check the download, model and caption checks.")
    print("No eligible new candidates.")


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
