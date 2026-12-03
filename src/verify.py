"""Verify esports facts via PandaScore / Liquipedia and draft copy with Gemini Free Tier."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any

import requests

from src.discover import CandidateItem


@dataclass
class VerifiedDraft:
    candidate: CandidateItem
    verified: bool
    verification_notes: str
    headline: str
    x_text: str
    ig_caption: str
    is_meme: bool


def fetch_pandascore_matches(slug: str | None) -> list[dict[str, Any]]:
    api_key = os.getenv("PANDASCORE_API_KEY", "").strip()
    if not api_key or not slug:
        return []
    try:
        resp = requests.get(
            f"https://api.pandascore.co/{slug}/matches",
            headers={"Authorization": f"Bearer {api_key}"},
            params={"sort": "-begin_at", "per_page": 10},
            timeout=20,
        )
        if resp.status_code != 200:
            return []
    except requests.exceptions.RequestException:
        return []
    matches = []
    for m in resp.json():
        opponents = [o.get("opponent", {}).get("name", "") for o in m.get("opponents", [])]
        matches.append(
            {
                "name": m.get("name"),
                "league": (m.get("league") or {}).get("name"),
                "tournament": (m.get("tournament") or {}).get("name"),
                "status": m.get("status"),
                "opponents": opponents,
                "results": m.get("results"),
                "winner": (m.get("winner") or {}).get("name"),
                "begin_at": m.get("begin_at"),
            }
        )
    return matches


def fetch_liquipedia_recent_changes(wiki: str | None) -> list[str]:
    if not wiki:
        return []
    user_agent = os.getenv(
        "LIQUIPEDIA_USER_AGENT",
        "AfterTheLobbyBot/1.0 (https://x.com/afterthelobbygg)",
    )
    time.sleep(2.1)
    try:
        resp = requests.get(
            f"https://liquipedia.net/{wiki}/api.php",
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
            params={
                "action": "query",
                "list": "recentchanges",
                "rcnamespace": 0,
                "rclimit": 15,
                "format": "json",
            },
            timeout=20,
        )
        if resp.status_code != 200:
            return []
    except requests.exceptions.RequestException:
        return []
    changes = resp.json().get("query", {}).get("recentchanges", [])
    return [c.get("title", "") for c in changes if c.get("title")]


def draft_and_verify_with_gemini(
    candidate: CandidateItem,
    match_context: list[dict[str, Any]],
    wiki_titles: list[str],
    brand_handle: str = "@afterthelobbygg",
) -> VerifiedDraft:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"

    if not api_key:
        credit = f"Clip via {candidate.creator}"
        return VerifiedDraft(
            candidate=candidate,
            verified=False,
            verification_notes="GEMINI_API_KEY not set; fallback draft generated for manual review.",
            headline=candidate.title[:55],
            x_text=f"[{candidate.game_label}] {candidate.title[:180]}\n\n{credit}",
            ig_caption=f"{candidate.title}\n\n{credit} | Follow {brand_handle} for daily esports highlights & memes.",
            is_meme=(candidate.kind == "meme_or_news"),
        )

    prompt = f"""You are the editor for After the Lobby ({brand_handle}), an esports account covering Counter-Strike 2, League of Legends, and Fortnite.
Evaluate the candidate post below strictly against the retrieved match context.
Rules:
1. Never invent scores, player names, or tournament names not present in the candidate or match context.
2. Match esports Twitter tone—short, sharp, and funny for trash-talk/co-stream reactions (under 240 chars); never sound corporate. Include credit to the creator/broadcast.
3. Write an Instagram caption with a short hook, clear credit, and 3-5 relevant hashtags.
4. Set verified=true ONLY if the claim is consistent with the context or is a pure gameplay highlight, esports reaction, or meme. Set verified=false if the clip is gambling/slots, off-topic IRL, or risky drama that shouldn't auto-post without review.
5. Return ONLY valid JSON with keys: verified (bool), verification_notes (str), headline (str, <=55 chars for video banner), x_text (str), ig_caption (str), is_meme (bool).

Candidate:
{json.dumps(candidate.__dict__, indent=2)}

Recent PandaScore Matches:
{json.dumps(match_context[:8], indent=2)}

Recent Liquipedia Wiki Pages:
{json.dumps(wiki_titles[:10], indent=2)}
"""

    fallback_models = [model, "gemini-3.5-flash-lite", "gemini-3.6-flash"]
    resp = None
    last_err = None
    for m in dict.fromkeys(fallback_models):
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                params={"key": api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35},
                },
                timeout=60,
            )
            if resp.status_code in (429, 500, 503):
                last_err = f"{m}: HTTP {resp.status_code} {resp.text[:160]}"
                time.sleep(3)
                continue
            resp.raise_for_status()
            break
        except requests.exceptions.RequestException as exc:
            last_err = f"{m}: {exc}"
            time.sleep(3)
            continue
    else:
        raise RuntimeError(f"All Gemini fallback models failed: {last_err}")

    raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(raw_text)

    return VerifiedDraft(
        candidate=candidate,
        verified=bool(parsed.get("verified", False)),
        verification_notes=str(parsed.get("verification_notes", "")),
        headline=str(parsed.get("headline", candidate.title[:55])),
        x_text=str(parsed.get("x_text", candidate.title[:220])),
        ig_caption=str(parsed.get("ig_caption", candidate.title)),
        is_meme=bool(parsed.get("is_meme", candidate.kind == "meme_or_news")),
    )
