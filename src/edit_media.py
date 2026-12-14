"""Download clips via yt-dlp and render 9:16 Reels (ffmpeg) or 1080x1080 meme cards (Pillow)."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from src.atl_rating import _load_font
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


def reel_overlay(headline: str, watermark: str, path: Path) -> None:
    layer = Image.new("RGBA", (1080, 1920))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((44, 255, 1036, 535), radius=28, fill=(10, 13, 26, 220))
    draw.rounded_rectangle((80, 297, 90, 327), radius=4, fill="#69f5ce")
    draw.text((106, 312), "AFTER THE LOBBY", font=_load_font(28, True),
              anchor="lm", fill="#69f5ce")
    for size in range(62, 24, -2):
        font = _load_font(size, True)
        lines = []
        for word in headline.upper().split():
            if lines and draw.textlength(lines[-1] + " " + word, font=font) <= 910:
                lines[-1] += " " + word
            else:
                lines.append(word)
        if len(lines) <= 2 and all(draw.textlength(line, font=font) <= 910 for line in lines):
            break
    else:
        raise ValueError("Headline does not fit")
    for i, line in enumerate(lines):
        draw.text((80, 418 + (2 * i - len(lines) + 1) * 36), line,
                  font=font, anchor="lm", fill="white")
    draw.text((540, 1390), watermark, font=_load_font(38, True), anchor="mm",
              stroke_width=3, stroke_fill="#101422", fill="white")
    layer.save(path)


def render_vertical_reel(
    input_video: Path,
    output_video: Path,
    headline: str,
    watermark: str = "@afterthelobbygg",
    max_duration: float = 25,
    start: float = 0,
) -> Path:
    """Convert a 16:9 gameplay clip into a 1080x1920 vertical Reel with blurred bg + text."""
    output_video.parent.mkdir(parents=True, exist_ok=True)
    overlay = output_video.with_suffix(".overlay.png")
    reel_overlay(headline, watermark, overlay)

    filter_complex = (
        "[0:v]scale=270:480:force_original_aspect_ratio=increase,"
        "crop=270:480,boxblur=6:2,scale=1080:1920[bg];"
        "[0:v]scale=1080:-2[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[comp];"
        "[comp][1:v]overlay=0:0[vout]"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss", str(start),
            "-i",
            str(input_video),
            "-i",
            str(overlay),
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
