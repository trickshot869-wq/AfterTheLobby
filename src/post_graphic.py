"""One-tap GitHub mobile trigger to render & publish Fortnite Game Winner or CS2 ATL Rating cards."""

from __future__ import annotations

import argparse
import yaml
from src.delivery import instagram_channel
import os
from pathlib import Path

from src.atl_rating import (
    CS2PlayerStats,
    compute_atl_rating,
    render_atl_rating_card,
    render_game_winner_card,
)
from src.host_media import upload_media
from src.publish_buffer import create_post

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish a branded After the Lobby graphic card")
    parser.add_argument("--mode", choices=["game_winner", "cs2_rating"], required=True)
    parser.add_argument("--game", default="Fortnite")
    parser.add_argument("--event", required=True)
    parser.add_argument("--match-label", default="Game Winner")
    parser.add_argument("--name", required=True, help="Winner name(s) or CS2 player name")
    parser.add_argument("--team", default="")
    parser.add_argument("--opponent", default="")
    parser.add_argument("--score", default="")
    parser.add_argument("--stat1-label", default="ELIMS / DAMAGE")
    parser.add_argument("--stat1-val", default="-")
    parser.add_argument("--stat2-label", default="POINTS / PLACEMENT")
    parser.add_argument("--stat2-val", default="1st")
    parser.add_argument("--kills", type=int, default=0)
    parser.add_argument("--deaths", type=int, default=1)
    parser.add_argument("--assists", type=int, default=0)
    parser.add_argument("--adr", type=float, default=75.0)
    parser.add_argument("--kast", type=float, default=70.0)
    parser.add_argument("--op-kills", type=int, default=0)
    parser.add_argument("--op-deaths", type=int, default=0)
    parser.add_argument("--multi-kills", type=int, default=0)
    parser.add_argument("--clutches", type=int, default=0)
    parser.add_argument("--note", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    out_path = ROOT / "tmp_media" / "manual_card.png"

    if args.mode == "game_winner":
        render_game_winner_card(
            game_label=args.game,
            event_name=args.event,
            match_label=args.match_label,
            winner_name=args.name,
            stat_1_label=args.stat1_label,
            stat_1_val=args.stat1_val,
            stat_2_label=args.stat2_label,
            stat_2_val=args.stat2_val,
            output_path=out_path,
            subtitle_note=args.note,
        )
        x_text = f"{args.match_label.upper()}: {args.name} take it in {args.event}! ({args.stat1_val}) #{args.game.replace(' ', '')}"
        ig_caption = f"{args.match_label}: {args.name} win in {args.event}!\n{args.note}\n\nFollow @afterthelobbygg for live tournament updates & ratings."
    else:
        stats = CS2PlayerStats(
            player=args.name,
            team=args.team or "Team",
            opponent=args.opponent or "Opponent",
            event=args.event,
            match_score=args.score or "BO3",
            kills=args.kills,
            deaths=args.deaths,
            assists=args.assists,
            adr=args.adr,
            kast=args.kast,
            opening_kills=args.op_kills,
            opening_deaths=args.op_deaths,
            multi_kills=args.multi_kills,
            clutches=args.clutches,
        )
        res = compute_atl_rating(stats)
        render_atl_rating_card(stats, out_path, subtitle_note=args.note)
        x_text = (
            f"ATL RATING: {stats.player} ({stats.team}) drops an {res.atl_index} (Tier {res.tier}) "
            f"vs {stats.opponent} ({stats.kills}-{stats.deaths}, {stats.adr:.1f} ADR) at {stats.event}! #CS2"
        )
        ig_caption = f"{stats.player} earns an {res.atl_index} ATL Index (Tier {res.tier}) at {stats.event}.\n\nFollow @afterthelobbygg for live CS2 ratings & highlights. #CS2 #Esports"

    if args.dry_run:
        print("DRY RUN:", out_path, x_text)
        return

    public_url = upload_media(out_path, resource_type="image")
    x_channel = os.getenv("BUFFER_X_CHANNEL_ID", "").strip()
    ig_channel = instagram_channel(yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf8")))

    if x_channel:
        print("Buffer X:", create_post(x_channel, x_text, public_url, "image", save_to_draft=False)["post"]["status"])
    if ig_channel:
        print("Buffer IG:", create_post(ig_channel, ig_caption, public_url, "image", save_to_draft=True, is_instagram=True)["post"]["status"])


if __name__ == "__main__":
    main()
