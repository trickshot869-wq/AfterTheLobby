"""Download clips via yt-dlp and render 9:16 Reels (ffmpeg) or 1080x1080 meme cards (Pillow)."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def download_clip(url: str, output_dir: Path, stem: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(output_dir / f"{stem}.%(ext)s")
    subprocess.run(
        [
            "yt-dlp",
            "--no-playlist",
            "--max-filesize",
            "80M",
            "-f",
            "mp4/bestvideo+bestaudio/best",
            "--merge-output-format",
            "mp4",
            "-o",
            out_template,
            url,
        ],
        check=True,
    )
    matches = list(output_dir.glob(f"{stem}.*"))
    if not matches:
        raise FileNotFoundError(f"yt-dlp did not produce a file for {url}")
    return matches[0]


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\u2019")
        .replace("%", "\\%")
    )


def render_vertical_reel(
    input_video: Path,
    output_video: Path,
    headline: str,
    watermark: str = "@afterthelobbygg",
    max_duration: int = 58,
) -> Path:
    """Convert a 16:9 gameplay clip into a 1080x1920 vertical Reel with blurred bg + text."""
    output_video.parent.mkdir(parents=True, exist_ok=True)
    safe_headline = _escape_drawtext("\n".join(textwrap.wrap(headline.upper(), width=26)[:2]))
    safe_watermark = _escape_drawtext(watermark)

    filter_complex = (
        "[0:v]scale=270:480:force_original_aspect_ratio=increase,"
        "crop=270:480,boxblur=6:2,scale=1080:1920[bg];"
        "[0:v]scale=1080:-2[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[comp];"
        f"[comp]drawbox=x=0:y=110:w=1080:h=210:color=black@0.55:t=fill,"
        f"drawtext=text='{safe_headline}':fontcolor=white:fontsize=46:"
        "x=(w-text_w)/2:y=165:line_spacing=10,"
        f"drawtext=text='{safe_watermark}':fontcolor=white@0.85:fontsize=34:"
        "x=(w-text_w)/2:y=1760[vout]"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-t",
            str(max_duration),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(output_video),
        ],
        check=True,
    )
    return output_video


def render_meme_card(
    output_image: Path,
    game_label: str,
    headline: str,
    subtext: str,
    watermark: str = "@afterthelobbygg",
) -> Path:
    """Create a clean 1080x1080 branded esports quote/meme/stat card."""
    output_image.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1080), color=(15, 18, 28))
    draw = ImageDraw.Draw(img)

    # Top accent bar
    draw.rectangle([(0, 0), (1080, 16)], fill=(99, 102, 241))

    try:
        font_tag = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 64)
        font_sub = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    except OSError:
        font_tag = ImageFont.load_default()
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    draw.text((80, 90), game_label.upper(), fill=(129, 140, 248), font=font_tag)

    wrapped_title = "\n".join(textwrap.wrap(headline, width=22)[:5])
    draw.multiline_text((80, 220), wrapped_title, fill=(248, 250, 252), font=font_title, spacing=18)

    wrapped_sub = "\n".join(textwrap.wrap(subtext, width=42)[:4])
    draw.multiline_text((80, 740), wrapped_sub, fill=(148, 163, 184), font=font_sub, spacing=10)

    draw.line([(80, 955), (1000, 955)], fill=(51, 65, 85), width=2)
    draw.text((80, 980), f"AFTER THE LOBBY  |  {watermark}", fill=(203, 213, 225), font=font_tag)

    img.save(output_image, format="PNG")
    return output_image
