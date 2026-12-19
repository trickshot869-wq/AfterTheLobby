"""CLI entrypoint for the After the Lobby $0 automation pipeline."""

from __future__ import annotations

import argparse
import json
import os
import time
import hashlib
from pathlib import Path

import yaml

from src.discover import discover_all, load_state, save_state
from src.edit_media import download_clip, render_vertical_reel
from src.host_media import upload_media
from src.publish_buffer import list_channels
from src.delivery import Ledger, instagram_channel
from src.verify import opener, select_highlight, audit_render, SkipClip

ROOT = Path(__file__).resolve().parent.parent


def run_pipeline(dry_run: bool = False) -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state_path = ROOT / "state" / "posted.json"
    state = load_state(state_path)

    cfg = config["publishing"]
    ledger = Ledger(ROOT, config)
    channels = {"x": os.getenv("BUFFER_X_CHANNEL_ID", "").strip(), "ig": instagram_channel(config)}
    available = [k for k, channel in channels.items() if channel and ledger.available(k, "clip")]
    breaking = bool(channels["x"] and cfg["x_auto_publish"] and "x" not in available
                    and ledger.available("x", "clip", extra=True))
    if breaking:
        available = ["x"]
    if not dry_run and not any(channels.values()):
        raise ValueError("Missing Buffer channel IDs")
    if not dry_run and not available:
        print("No clip slots or channels available.")
        return

    cache_path = ROOT / "state" / "reviewed.json"
    now = int(time.time())
    prior = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    reviewed = {k: v for k, v in prior.items() if now - 8 * 3600 < v <= now}
    def key(item):
        return hashlib.sha256(item.encode()).hexdigest()[:24]

    discovered = discover_all(config, state)
    print(f"Discovery: {len(discovered)} unique, {sum(key(c.item_id) in reviewed for c in discovered)} recently reviewed")
    discovered = [c for c in discovered if key(c.item_id) not in reviewed]
    candidates = ledger.rank(discovered)
    if breaking:
        fresh = ledger.breaking_leads()
        candidates = [c for c in candidates if c.game_key == "fortnite"
                      and any(s in fresh for s in c.extra.get("leads", []))]
    if dry_run and not candidates:
        candidates = discovered
    watermark = config["brand"]["watermark_text"]
    work_dir = ROOT / "tmp_media"
    errors = 0
    best = None
    recent = tuple(r["opener"] for r in ledger.recent()[-12:])
    attempts = 0
    for cand in candidates:
        if attempts >= cfg["max_candidates_per_run"]:
            break
        if cand.source != "twitch_clip" or cand.kind != "clip":
            continue
        if any(ledger.has(cand.item_id, k) for k in channels):
            continue
        if attempts:
            time.sleep(6)
        attempts += 1
        try:
            slug = cand.item_id.replace(":", "_")
            video = download_clip(cand.url, work_dir / "raw", slug)
            draft = select_highlight(cand, video, recent, cfg["max_duration"])
            if draft.story_id and any(r.get("story_id") == draft.story_id for r in ledger.recent()):
                raise SkipClip("already covered this report")
            media_file = render_vertical_reel(
                video, work_dir / "rendered" / f"{slug}_reel.mp4",
                draft.headline, watermark, max_duration=draft.end - draft.start, start=draft.start,
            )
            audit_render(media_file, draft)
            if breaking and not ledger.breaking_ok(draft):
                raise SkipClip("not a confirmed breaking roster change")
            # A famous creator can turn out to have only gameplay. Review other
            # categories before spending a scarce slot on a Fortnite play.
            if best is None or draft.lane != "fortnite_play" or draft.quality > best[1].quality:
                best = cand, draft, media_file
            if draft.lane != "fortnite_play":
                break
        except SkipClip as exc:
            print(f"Skipped {cand.game_key} {cand.creator}: {exc}")
            if not dry_run and str(exc) != "not a confirmed breaking roster change":
                reviewed[key(cand.item_id)] = now
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(reviewed, sort_keys=True, indent=2) + "\n")
            continue
        except Exception as exc:
            errors += 1
            print(f"Skipping {cand.item_id}: {type(exc).__name__}")
            continue

    if best:
        cand, draft, media_file = best
        print(f"Approved {draft.lane} score={draft.quality} cut={draft.start}-{draft.end}")
        if dry_run:
            print(json.dumps(dict(item=cand.item_id, verified=draft.verified,
                                  game=cand.game_label, file=str(media_file))))
            return
        media_type = "video"
        public_url = upload_media(media_file, resource_type=media_type)
        # Never submit another candidate after a mutation, even on an ambiguous timeout.
        saved = False
        failed = []
        for k in available:
            to_draft = k == "ig" or not cfg["x_auto_publish"] or not draft.verified
            ok = ledger.submit(k, channels[k], cand.item_id, cand.game_key, "clip",
                               draft.x_text if k == "x" else draft.ig_caption,
                               public_url, media_type, to_draft, cand.creator, opener(draft.x_text),
                               draft.lane, draft.story_id, round(draft.end - draft.start, 2),
                               exception=draft if breaking else None)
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
    if errors:
        raise RuntimeError("No reviewed candidate passed. Check the download, model and caption checks.")
    print("No qualifying highlight. No submission.")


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
