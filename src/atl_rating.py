"""After the Lobby (ATL) CS2 Player Rating System + 1080x1080 Rating Card Renderer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


@dataclass
class CS2PlayerStats:
    player: str
    team: str
    opponent: str
    event: str
    match_score: str
    kills: int
    deaths: int
    assists: int
    adr: float
    kast: float  # percentage 0-100
    opening_kills: int = 0
    opening_deaths: int = 0
    multi_kills: int = 0
    clutches: int = 0


@dataclass
class ATLRatingResult:
    atl_index: float  # 0-99 FIFA/esports-style rating
    tier: str  # S, A, B, C, D
    kd_ratio: float
    opening_diff: int


def compute_atl_rating(s: CS2PlayerStats) -> ATLRatingResult:
    """Compute the transparent After the Lobby CS2 Rating (ATL Index, 0-99 scale).

    Components (centered around 70 = average Tier-1 pro map):
      - ADR (25%): baseline 75.0
      - K/D Ratio (25%): baseline 1.00
      - KAST % (20%): baseline 70.0%
      - Opening Duel Diff (15%): (OpK - OpD)
      - Round-Swing Plays (15%): multi-kills + 2 * clutches
    """
    kd = s.kills / max(s.deaths, 1)
    op_diff = s.opening_kills - s.opening_deaths

    adr_score = 70.0 + (s.adr - 75.0) * 0.85
    kd_score = 70.0 + (kd - 1.00) * 45.0
    kast_score = 70.0 + (s.kast - 70.0) * 1.4
    opening_score = 70.0 + op_diff * 3.5
    swing_score = 62.0 + (s.multi_kills * 2.2) + (s.clutches * 6.0)

    raw = (
        0.25 * adr_score
        + 0.25 * kd_score
        + 0.20 * kast_score
        + 0.15 * opening_score
        + 0.15 * swing_score
    )
    clamped = round(max(35.0, min(99.0, raw)), 1)

    if clamped >= 88.0:
        tier = "S"
    elif clamped >= 80.0:
        tier = "A"
    elif clamped >= 70.0:
        tier = "B"
    elif clamped >= 60.0:
        tier = "C"
    else:
        tier = "D"

    return ATLRatingResult(
        atl_index=clamped,
        tier=tier,
        kd_ratio=round(kd, 2),
        opening_diff=op_diff,
    )


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    try:
        return ImageFont.truetype("arialbd.ttf" if bold else "arial.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def render_atl_rating_card(
    stats: CS2PlayerStats,
    output_path: Path,
    subtitle_note: str = "",
    watermark: str = "@afterthelobbygg",
) -> Path:
    """Render a 1080x1080 broadcast-style ATL Player Rating Card for X and Instagram."""
    res = compute_atl_rating(stats)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Color palette: deep slate navy + electric cyan/indigo + tier badge accent
    bg = (11, 15, 25)
    card_bg = (20, 27, 45)
    border = (45, 58, 86)
    accent = (56, 189, 248)  # electric cyan
    tier_colors = {
        "S": (250, 204, 21),   # gold
        "A": (56, 189, 248),   # cyan
        "B": (74, 222, 128),   # green
        "C": (251, 146, 60),   # orange
        "D": (248, 113, 113),  # red
    }
    tier_col = tier_colors.get(res.tier, accent)

    img = Image.new("RGB", (1080, 1080), color=bg)
    draw = ImageDraw.Draw(img)

    # Top accent strip
    draw.rectangle([(0, 0), (1080, 14)], fill=tier_col)

    f_eyebrow = _load_font(26, bold=True)
    f_event = _load_font(24, bold=False)
    f_player = _load_font(78, bold=True)
    f_team = _load_font(34, bold=True)
    f_big_num = _load_font(96, bold=True)
    f_tier_lbl = _load_font(22, bold=True)
    f_stat_val = _load_font(42, bold=True)
    f_stat_lbl = _load_font(24, bold=True)
    f_note = _load_font(24, bold=False)
    f_footer = _load_font(26, bold=True)

    # Header
    draw.text((70, 56), "ATL PLAYER INDEX  |  CS2", fill=accent, font=f_eyebrow)
    draw.text((70, 96), f"{stats.event}  •  {stats.team} vs {stats.opponent} ({stats.match_score})", fill=(148, 163, 184), font=f_event)

    # Main player banner box
    draw.rounded_rectangle([(70, 165), (1010, 445)], radius=24, fill=card_bg, outline=border, width=2)
    draw.text((110, 205), stats.player, fill=(248, 250, 252), font=f_player)
    draw.text((110, 315), stats.team.upper(), fill=tier_col, font=f_team)
    draw.text((110, 368), f"K-D-A: {stats.kills}-{stats.deaths}-{stats.assists}   |   K/D: {res.kd_ratio:.2f}", fill=(203, 213, 225), font=f_event)

    # Big ATL Rating Badge on the right
    badge_x1, badge_y1, badge_x2, badge_y2 = 640, 195, 975, 415
    draw.rounded_rectangle([(badge_x1, badge_y1), (badge_x2, badge_y2)], radius=20, fill=(13, 19, 34), outline=tier_col, width=4)
    score_str = f"{res.atl_index:.1f}"
    bbox = draw.textbbox((0, 0), score_str, font=f_big_num)
    sw = bbox[2] - bbox[0]
    draw.text((badge_x1 + (badge_x2 - badge_x1 - sw) / 2, 222), score_str, fill=tier_col, font=f_big_num)
    tier_str = f"TIER {res.tier}  •  ATL RATING"
    tbbox = draw.textbbox((0, 0), tier_str, font=f_tier_lbl)
    tw = tbbox[2] - tbbox[0]
    draw.text((badge_x1 + (badge_x2 - badge_x1 - tw) / 2, 358), tier_str, fill=(226, 232, 240), font=f_tier_lbl)

    # 2x2 Stat Grid
    tiles = [
        ("ADR (DAMAGE / RD)", f"{stats.adr:.1f}"),
        ("KAST CONSISTENCY", f"{stats.kast:.1f}%"),
        ("OPENING DUELS", f"{stats.opening_kills}:{stats.opening_deaths} ({res.opening_diff:+d})"),
        ("MULTI-KILLS / CLUTCHES", f"{stats.multi_kills} MK  •  {stats.clutches} 1vX"),
    ]
    grid_coords = [
        (70, 485, 520, 655),
        (560, 485, 1010, 655),
        (70, 690, 520, 860),
        (560, 690, 1010, 860),
    ]
    for (lbl, val), (x1, y1, x2, y2) in zip(tiles, grid_coords):
        draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=18, fill=card_bg, outline=border, width=2)
        draw.text((x1 + 32, y1 + 28), lbl, fill=(148, 163, 184), font=f_stat_lbl)
        draw.text((x1 + 32, y1 + 78), val, fill=(248, 250, 252), font=f_stat_val)

    # Bottom takeaway / source note
    note_text = subtitle_note or "Formula: ADR (25%) + K/D (25%) + KAST (20%) + Opening Duels (15%) + MK/Clutch (15%)"
    draw.text((70, 902), note_text, fill=(148, 163, 184), font=f_note)

    # Footer bar
    draw.line([(70, 965), (1010, 965)], fill=border, width=2)
    draw.text((70, 992), f"AFTER THE LOBBY   |   {watermark}", fill=(226, 232, 240), font=f_footer)
    src_lbl = "DATA: HLTV"
    sbbox = draw.textbbox((0, 0), src_lbl, font=f_footer)
    draw.text((1010 - (sbbox[2] - sbbox[0]), 992), src_lbl, fill=(100, 116, 139), font=f_footer)

    img.save(output_path, format="PNG")
    return output_path


@dataclass
class LoLPlayerStats:
    player: str
    team: str
    opponent: str
    champion: str
    event: str
    kills: int
    deaths: int
    assists: int
    damage_to_champs: int
    game_minutes: float
    cs: int = 0


def compute_lol_atl_rating(s: LoLPlayerStats) -> ATLRatingResult:
    """Compute ATL Player Index (0-99) for a pro League of Legends game."""
    mins = max(s.game_minutes, 10.0)
    kda = (s.kills + s.assists) / max(s.deaths, 1)
    dpm = s.damage_to_champs / mins
    cspm = s.cs / mins

    kda_score = 70.0 + (kda - 3.5) * 6.5
    dpm_score = 70.0 + (dpm - 550.0) * 0.05
    cspm_score = 70.0 + (cspm - 7.5) * 4.0

    raw = 0.45 * kda_score + 0.40 * dpm_score + 0.15 * cspm_score
    clamped = round(max(35.0, min(99.0, raw)), 1)
    tier = "S" if clamped >= 88 else "A" if clamped >= 80 else "B" if clamped >= 70 else "C" if clamped >= 60 else "D"
    return ATLRatingResult(atl_index=clamped, tier=tier, kd_ratio=round(kda, 2), opening_diff=0)


def render_final_score_card(
    game_label: str,
    event_name: str,
    team_a: str,
    score_a: int,
    team_b: str,
    score_b: int,
    output_path: Path,
    subtitle_note: str = "",
    watermark: str = "@afterthelobbygg",
) -> Path:
    """Render a 1080x1080 broadcast-style FINAL SCORE graphic for CS2 & LoL matches."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bg = (11, 15, 25)
    card_bg = (20, 27, 45)
    border = (45, 58, 86)
    accent = (56, 189, 248)
    win_col = (74, 222, 128)
    lose_col = (148, 163, 184)

    img = Image.new("RGB", (1080, 1080), color=bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (1080, 14)], fill=accent)

    f_eyebrow = _load_font(26, bold=True)
    f_event = _load_font(26, bold=False)
    f_team = _load_font(44, bold=True)
    f_score = _load_font(120, bold=True)
    f_tag = _load_font(24, bold=True)
    f_note = _load_font(26, bold=False)
    f_footer = _load_font(26, bold=True)

    draw.text((70, 60), f"FINAL SCORE  |  {game_label.upper()}", fill=accent, font=f_eyebrow)
    draw.text((70, 104), event_name[:64], fill=(148, 163, 184), font=f_event)

    a_won = score_a >= score_b
    # Team A Box (Left)
    draw.rounded_rectangle([(70, 210), (515, 760)], radius=24, fill=card_bg, outline=win_col if a_won else border, width=4 if a_won else 2)
    # Team B Box (Right)
    draw.rounded_rectangle([(565, 210), (1010, 760)], radius=24, fill=card_bg, outline=win_col if not a_won else border, width=4 if not a_won else 2)

    for (x1, x2, name, sc, won) in [
        (70, 515, team_a, score_a, a_won),
        (565, 1010, team_b, score_b, not a_won),
    ]:
        cx = (x1 + x2) / 2
        badge = "WINNER" if won else "DEFEATED"
        bb = draw.textbbox((0, 0), badge, font=f_tag)
        draw.text((cx - (bb[2] - bb[0]) / 2, 255), badge, fill=win_col if won else lose_col, font=f_tag)

        # Fit team name cleanly
        tname = name[:16]
        tb = draw.textbbox((0, 0), tname, font=f_team)
        draw.text((cx - (tb[2] - tb[0]) / 2, 345), tname, fill=(248, 250, 252), font=f_team)

        s_str = str(sc)
        sb = draw.textbbox((0, 0), s_str, font=f_score)
        draw.text((cx - (sb[2] - sb[0]) / 2, 470), s_str, fill=win_col if won else lose_col, font=f_score)

    # Center VS pill
    draw.rounded_rectangle([(495, 455), (585, 525)], radius=18, fill=(11, 15, 25), outline=border, width=2)
    vb = draw.textbbox((0, 0), "VS", font=f_eyebrow)
    draw.text((540 - (vb[2] - vb[0]) / 2, 474), "VS", fill=(203, 213, 225), font=f_eyebrow)

    if subtitle_note:
        draw.text((70, 840), subtitle_note[:72], fill=(203, 213, 225), font=f_note)

    draw.line([(70, 955), (1010, 955)], fill=border, width=2)
    draw.text((70, 985), f"AFTER THE LOBBY   |   {watermark}", fill=(226, 232, 240), font=f_footer)
    src = "LIVE RESULTS"
    sb = draw.textbbox((0, 0), src, font=f_footer)
    draw.text((1010 - (sb[2] - sb[0]), 985), src, fill=(100, 116, 139), font=f_footer)

    img.save(output_path, format="PNG")
    return output_path


def render_game_winner_card(
    game_label: str,
    event_name: str,
    match_label: str,
    winner_name: str,
    stat_1_label: str,
    stat_1_val: str,
    stat_2_label: str,
    stat_2_val: str,
    output_path: Path,
    subtitle_note: str = "",
    watermark: str = "@afterthelobbygg",
) -> Path:
    """Render a 1080x1080 GAME WINNER / LEADERBOARD card for Fortnite cups & creator events."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bg = (11, 15, 25)
    card_bg = (20, 27, 45)
    border = (45, 58, 86)
    gold = (250, 204, 21)
    accent = (129, 140, 248)

    img = Image.new("RGB", (1080, 1080), color=bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (1080, 14)], fill=gold)

    f_eyebrow = _load_font(26, bold=True)
    f_event = _load_font(28, bold=False)
    f_winner = _load_font(72, bold=True)
    f_sub = _load_font(30, bold=True)
    f_stat_lbl = _load_font(24, bold=True)
    f_stat_val = _load_font(46, bold=True)
    f_note = _load_font(25, bold=False)
    f_footer = _load_font(26, bold=True)

    draw.text((70, 58), f"{match_label.upper()}  |  {game_label.upper()}", fill=gold, font=f_eyebrow)
    draw.text((70, 100), event_name[:60], fill=(148, 163, 184), font=f_event)

    # Winner Hero Box
    draw.rounded_rectangle([(70, 180), (1010, 515)], radius=26, fill=card_bg, outline=gold, width=4)
    draw.text((110, 225), "VICTORY ROYALE / WINNER", fill=accent, font=f_sub)
    draw.text((110, 300), winner_name[:22], fill=(248, 250, 252), font=f_winner)
    if subtitle_note:
        draw.text((110, 425), subtitle_note[:60], fill=(203, 213, 225), font=f_note)

    # Two Stat Tiles
    tiles = [
        (stat_1_label.upper(), stat_1_val, (70, 565, 520, 780)),
        (stat_2_label.upper(), stat_2_val, (560, 565, 1010, 780)),
    ]
    for lbl, val, (x1, y1, x2, y2) in tiles:
        draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=20, fill=card_bg, outline=border, width=2)
        draw.text((x1 + 34, y1 + 36), lbl[:24], fill=(148, 163, 184), font=f_stat_lbl)
        draw.text((x1 + 34, y1 + 98), val[:18], fill=(248, 250, 252), font=f_stat_val)

    draw.line([(70, 955), (1010, 955)], fill=border, width=2)
    draw.text((70, 985), f"AFTER THE LOBBY   |   {watermark}", fill=(226, 232, 240), font=f_footer)
    src = "LIVE COVERAGE"
    sb = draw.textbbox((0, 0), src, font=f_footer)
    draw.text((1010 - (sb[2] - sb[0]), 985), src, fill=(100, 116, 139), font=f_footer)

    img.save(output_path, format="PNG")
    return output_path
