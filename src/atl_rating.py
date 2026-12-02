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
    return ImageFont.load_default()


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
