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
from datetime import datetime, timezone
from src.delivery import Ledger, instagram_channel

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
        raise ValueError("Missing PANDASCORE_API_KEY")
    resp = requests.get(
        f"https://api.pandascore.co/{slug}/matches/past",
        headers={"Authorization": f"Bearer {api_key}"},
        params={"sort": "-end_at", "per_page": 8},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def run_results_bot(dry_run: bool = False) -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state_path = ROOT / "state" / "results_posted.json"
    posted = load_posted_matches(state_path)

    x_channel = os.getenv("BUFFER_X_CHANNEL_ID", "").strip()
    ig_channel = instagram_channel(config)
    watermark = config.get("brand", {}).get("watermark_text", "@afterthelobbygg")
    out_dir = ROOT / "tmp_media" / "results"

    ledger = Ledger(ROOT, config)
    channels = {k: v for k, v in {"x": x_channel, "ig": ig_channel}.items() if v}
    if not dry_run and not channels:
        raise ValueError("Missing Buffer channel IDs")
    available = {k for k in channels if ledger.available(k, "result")}
    if not dry_run and not available:
        print("No score slots available.")
        return
    # Alternate priority to avoid starving League on busy CS2 days.
    games = ["counter_strike", "league_of_legends"]
    last = next((r for r in reversed(ledger.rows) if r["kind"] == "result" and r["channel"] == "x"), None)
    if last and last["game"] == games[0]:
        games.reverse()
    sent_count = 0
    for game_key in games:
        gcfg = config.get("games", {}).get(game_key)
        if not gcfg or not gcfg.get("pandascore_slug"):
            continue
        matches = fetch_recent_finished_matches(gcfg["pandascore_slug"])
        print(f"{game_key}: {len(matches)} past matches returned")
        for m in matches:
            if sent_count >= 3:
                break
            mid = f"{game_key}:{m.get('id')}"
            if mid in posted or m.get("status") != "finished":
                continue
            if not m.get("id") or not m.get("end_at"):
                continue
            try:
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(m["end_at"])).total_seconds()
            except (TypeError, ValueError):
                continue
            if not 0 <= age <= config["publishing"]["max_result_age_hours"] * 3600:
                continue
            pending = [k for k in channels if not ledger.has(mid, k)]
            # Never use an IG-only slot for a new final while X is cooling down.
            if not dry_run and "x" in pending and "x" not in available:
                continue
            if not dry_run and (not pending or not available.intersection(pending)):
                continue
            if (m.get("tournament") or {}).get("tier") not in config["publishing"]["result_tiers"]:
                continue
            opponents = m.get("opponents") or []
            results = m.get("results") or []
            if (len(opponents) != 2 or len(results) != 2
                    or any(not (o.get("opponent") or {}).get("name") for o in opponents)
                    or any(type(r.get("score")) is not int or r["score"] < 0 or not r.get("team_id") for r in results)
                    or any((o["opponent"].get("id") not in {r["team_id"] for r in results}) for o in opponents)):
                continue

            team_a = opponents[0]["opponent"]["name"]
            team_b = opponents[1]["opponent"]["name"]
            scores = {r["team_id"]: int(r.get("score", 0)) for r in results}
            score_a = scores.get(opponents[0]["opponent"]["id"], 0)
            score_b = scores.get(opponents[1]["opponent"]["id"], 0)
            if score_a == score_b:
                continue
            winner_id = opponents[int(score_b > score_a)]["opponent"]["id"]
            if m.get("winner_id") and m["winner_id"] != winner_id:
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
            failed = []
            for k in pending:
                if k not in available:
                    continue
                ok = ledger.submit(k, channels[k], mid, game_key, "result",
                                   x_text if k == "x" else ig_caption, public_url, "image",
                                   k == "ig" or not config["publishing"]["x_auto_publish"])
                if not ok:
                    failed.append(k)
            if failed:
                raise RuntimeError(f"Check Buffer score receipts for {failed}")
            if all(any(r["item"] == mid and r["channel"] == k
                       and r["status"] not in ("unknown", "rejected") for r in ledger.rows)
                   for k in channels):
                posted.add(mid)
                save_posted_matches(state_path, posted)
            return
    if not sent_count:
        print("No new eligible finals inside the freshness window.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated CS2 & LoL Final Score Graphic Bot")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run_results_bot(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
