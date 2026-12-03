"""Automated CS2 & League of Legends Final Score Graphic Bot (PandaScore Free API + Buffer)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import requests
import yaml

from src.atl_rating import render_final_score_card
from src.host_media import upload_media
from src.publish_buffer import create_post

ROOT = Path(__file__).resolve().parent.parent


def load_posted_matches(state_path: Path) -> set[str]:
    if not state_path.exists():
        return set()
    return set(json.loads(state_path.read_text(encoding="utf-8")).get("match_ids", []))


def save_posted_matches(state_path: Path, match_ids: set[str], max_keep: int = 1000) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"match_ids": sorted(match_ids)[-max_keep:]}, indent=2),
        encoding="utf-8",
    )


def fetch_recent_finished_matches(slug: str) -> list[dict[str, Any]]:
    api_key = os.getenv("PANDASCORE_API_KEY", "").strip()
    if not api_key:
        return []
    resp = requests.get(
        f"https://api.pandascore.co/{slug}/matches/past",
        headers={"Authorization": f"Bearer {api_key}"},
        params={"sort": "-end_at", "per_page": 8},
        timeout=20,
    )
    if resp.status_code != 200:
        return []
    return resp.json()


def run_results_bot(dry_run: bool = False) -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state_path = ROOT / "state" / "results_posted.json"
    posted = load_posted_matches(state_path)

    x_channel = os.getenv("BUFFER_X_CHANNEL_ID", "").strip()
    ig_channel = os.getenv("BUFFER_IG_CHANNEL_ID", "").strip()
    watermark = config.get("brand", {}).get("watermark_text", "@afterthelobbygg")
    out_dir = ROOT / "tmp_media" / "results"

    sent_count = 0
    for game_key in ("counter_strike", "league_of_legends"):
        gcfg = config.get("games", {}).get(game_key)
        if not gcfg or not gcfg.get("pandascore_slug"):
            continue
        matches = fetch_recent_finished_matches(gcfg["pandascore_slug"])
        for m in matches:
            if sent_count >= 3:
                break
            mid = f"{game_key}:{m.get('id')}"
            if mid in posted or m.get("status") != "finished":
                continue
            opponents = m.get("opponents") or []
            results = m.get("results") or []
            if len(opponents) < 2 or len(results) < 2:
                continue

            team_a = opponents[0]["opponent"]["name"]
            team_b = opponents[1]["opponent"]["name"]
            scores = {r["team_id"]: int(r.get("score", 0)) for r in results}
            score_a = scores.get(opponents[0]["opponent"]["id"], 0)
            score_b = scores.get(opponents[1]["opponent"]["id"], 0)
            if score_a == 0 and score_b == 0:
                continue

            league = (m.get("league") or {}).get("name", "")
            tournament = (m.get("tournament") or {}).get("name", "")
            event_name = f"{league} • {tournament}".strip(" •")
            winner = team_a if score_a > score_b else team_b
            loser = team_b if score_a > score_b else team_a
            hi, lo = max(score_a, score_b), min(score_a, score_b)

            card_path = out_dir / f"{mid.replace(':', '_')}.png"
            render_final_score_card(
                game_label=gcfg["label"],
                event_name=event_name,
                team_a=team_a,
                score_a=score_a,
                team_b=team_b,
                score_b=score_b,
                output_path=card_path,
                subtitle_note=f"{winner} defeat {loser} {hi}-{lo} in {tournament or league}.",
                watermark=watermark,
            )

            tag = "#CS2" if game_key == "counter_strike" else "#LoLEsports"
            x_text = f"FINAL: {winner} defeat {loser} {hi}-{lo} at {event_name}! {tag}"
            ig_caption = f"FINAL SCORE: {winner} {hi}-{lo} {loser} ({event_name}).\n\nFollow {watermark} for live scores, highlights & ratings. {tag} #Esports"

            if dry_run:
                print(json.dumps({"match_id": mid, "x_text": x_text, "card": str(card_path)}, indent=2))
                sent_count += 1
                continue

            public_url = upload_media(card_path, resource_type="image")
            if x_channel:
                print("Buffer X Result Card:", create_post(x_channel, x_text, public_url, "image", save_to_draft=False))
            if ig_channel:
                print("Buffer IG Result Card:", create_post(ig_channel, ig_caption, public_url, "image", save_to_draft=True, is_instagram=True))

            posted.add(mid)
            save_posted_matches(state_path, posted)
            sent_count += 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated CS2 & LoL Final Score Graphic Bot")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run_results_bot(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
