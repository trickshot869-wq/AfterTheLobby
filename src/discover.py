"""Discover top tournament & creator clips with anti-duplicate VOD/title fingerprinting and game balancing."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests


@dataclass
class CandidateItem:
    item_id: str
    game_key: str
    game_label: str
    source: str  # "twitch_clip" or "reddit_post"
    kind: str  # "clip" or "meme_or_news"
    title: str
    url: str
    creator: str
    score: int
    created_at: str
    play_key: str = ""  # Deduplicates different viewer clips of the exact same moment
    extra: dict[str, Any] = field(default_factory=dict)


def _normalize_words(text: str) -> set[str]:
    stop = {"the", "a", "an", "to", "of", "in", "on", "for", "with", "at", "by", "is", "it", "this", "that", "clip"}
    words = set(re.findall(r"[a-z0-9]{3,}", text.lower()))
    return words - stop


def build_play_key(
    broadcaster: str,
    video_id: str | None,
    vod_offset: int | float | None,
    created_at: str,
    window_seconds: int = 120,
) -> str:
    """Group clips from the exact same broadcast moment even when different viewers clipped it."""
    b = broadcaster.lower().strip()
    if video_id and vod_offset is not None:
        bucket = int(float(vod_offset)) // max(window_seconds, 30)
        return f"vod:{b}:{video_id}:{bucket}"
    if created_at:
        try:
            ts = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00")).timestamp()
            bucket = int(ts) // max(window_seconds, 60)
            return f"ts:{b}:{bucket}"
        except ValueError:
            pass
    return ""


def is_similar_title(title: str, recent_titles: list[str], threshold: float = 0.55) -> bool:
    words = _normalize_words(title)
    if len(words) < 2:
        return False
    for prev in recent_titles:
        pwords = _normalize_words(prev)
        if len(pwords) < 2:
            continue
        overlap = len(words & pwords) / max(min(len(words), len(pwords)), 1)
        if overlap >= threshold:
            return True
    return False


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {"seen_ids": [], "seen_play_keys": [], "recent_titles": []}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return {
        "seen_ids": list(data.get("seen_ids", [])),
        "seen_play_keys": list(data.get("seen_play_keys", [])),
        "recent_titles": list(data.get("recent_titles", [])),
    }


def save_state(state_path: Path, state: dict[str, Any], max_keep: int = 1500) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "seen_ids": state.get("seen_ids", [])[-max_keep:],
        "seen_play_keys": state.get("seen_play_keys", [])[-max_keep:],
        "recent_titles": state.get("recent_titles", [])[-200:],
    }
    state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# Backwards-compatible aliases
def load_seen_ids(state_path: Path) -> set[str]:
    return set(load_state(state_path)["seen_ids"])


def save_seen_ids(state_path: Path, seen_ids: set[str], max_keep: int = 1500) -> None:
    state = load_state(state_path)
    state["seen_ids"] = sorted(seen_ids)
    save_state(state_path, state, max_keep=max_keep)


def get_twitch_app_token(client_id: str, client_secret: str) -> str:
    resp = requests.post(
        "https://id.twitch.tv/oauth2/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
        },
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_twitch_clips(
    game_key: str,
    game_label: str,
    channel_logins: list[str],
    lookback_minutes: int = 30,
    min_views: int = 30,
    dedup_window_seconds: int = 120,
) -> list[CandidateItem]:
    client_id = os.getenv("TWITCH_CLIENT_ID", "").strip()
    client_secret = os.getenv("TWITCH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret or not channel_logins:
        return []

    token = get_twitch_app_token(client_id, client_secret)
    headers = {"Client-Id": client_id, "Authorization": f"Bearer {token}"}

    users_resp = requests.get(
        "https://api.twitch.tv/helix/users",
        headers=headers,
        params=[("login", login) for login in channel_logins],
        timeout=20,
    )
    users_resp.raise_for_status()
    broadcasters = users_resp.json().get("data", [])

    started_at = (
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=lookback_minutes)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    items: list[CandidateItem] = []
    counts = Counter()
    for b in broadcasters:
        clips_resp = requests.get(
            "https://api.twitch.tv/helix/clips",
            headers=headers,
            params={
                "broadcaster_id": b["id"],
                "started_at": started_at,
                "first": 25,
            },
            timeout=20,
        )
        if clips_resp.status_code != 200:
            counts["http_error"] += 1
            continue
        allowed_game_ids = {
            "counter_strike": "32399",
            "league_of_legends": "21779",
            "fortnite": "33214",
        }
        blocked_words = ("slot", "gamba", "casino", "rainbet", "stake", "blackjack", "roulette", "max win", "bonus buy")
        expected_gid = allowed_game_ids.get(game_key)
        raw_clips = clips_resp.json().get("data", [])
        print(f"[Twitch] {b['login']}: {len(raw_clips)} raw clips")
        for clip in raw_clips:
            if expected_gid and str(clip.get("game_id", "")) != expected_gid:
                counts["other_game"] += 1
                continue
            title_lower = clip.get("title", "").lower()
            if any(w in title_lower for w in blocked_words):
                counts["blocked"] += 1
                continue
            views = int(clip.get("view_count", 0))
            if views < min_views:
                counts["low_views"] += 1
                continue
            creator = clip.get("broadcaster_name", b.get("display_name", ""))
            play_key = build_play_key(
                broadcaster=creator,
                video_id=clip.get("video_id") or None,
                vod_offset=clip.get("vod_offset"),
                created_at=clip.get("created_at", ""),
                window_seconds=dedup_window_seconds,
            )
            items.append(
                CandidateItem(
                    item_id=f"twitch:{clip['id']}",
                    game_key=game_key,
                    game_label=game_label,
                    source="twitch_clip",
                    kind="clip",
                    title=clip.get("title", "").strip(),
                    url=clip.get("url", ""),
                    creator=creator,
                    score=views,
                    created_at=clip.get("created_at", ""),
                    play_key=play_key,
                    extra={
                        "duration": clip.get("duration", 0),
                        "thumbnail_url": clip.get("thumbnail_url", ""),
                        "video_id": clip.get("video_id", ""),
                        "vod_offset": clip.get("vod_offset"),
                    },
                )
            )
    print(f"{game_key}: {len(items)} eligible before dedup, exclusions {dict(counts)}")
    return items


def fetch_reddit_candidates(
    game_key: str,
    game_label: str,
    subreddits: list[str],
    limit: int = 10,
) -> list[CandidateItem]:
    headers = {"User-Agent": "AfterTheLobbyBot/1.0 (esports curator)"}
    items: list[CandidateItem] = []
    for sub in subreddits:
        try:
            resp = requests.get(
                f"https://www.reddit.com/r/{sub}/hot.json",
                headers=headers,
                params={"limit": limit},
                timeout=15,
            )
            if resp.status_code != 200:
                continue
        except requests.exceptions.RequestException:
            continue
        children = resp.json().get("data", {}).get("children", [])
        for child in children:
            post = child.get("data", {})
            if post.get("stickied") or post.get("over_18"):
                continue
            ups = int(post.get("ups", 0))
            if ups < 250:
                continue
            url = post.get("url_overridden_by_dest") or post.get("url", "")
            is_clip = "clips.twitch.tv" in url or post.get("is_video", False)
            items.append(
                CandidateItem(
                    item_id=f"reddit:{post['id']}",
                    game_key=game_key,
                    game_label=game_label,
                    source="reddit_post",
                    kind="clip" if is_clip else "meme_or_news",
                    title=post.get("title", "").strip(),
                    url=url,
                    creator=f"r/{sub} (u/{post.get('author', 'unknown')})",
                    score=ups,
                    created_at=dt.datetime.fromtimestamp(
                        post.get("created_utc", 0), tz=dt.timezone.utc
                    ).isoformat(),
                    extra={
                        "permalink": f"https://reddit.com{post.get('permalink', '')}",
                        "flair": post.get("link_flair_text") or "",
                    },
                )
            )
    return items


def review_key(item):
    return hashlib.sha256(item.encode()).hexdigest()[:24]


def discover_all(config: dict[str, Any], state: dict[str, Any]) -> list[CandidateItem]:
    pub = config.get("publishing", {})
    lookback_mins = int(pub.get("lookback_minutes", 30))
    min_views = int(pub.get("min_clip_views", 30))
    dedup_win = int(pub.get("dedup_window_seconds", 120))

    seen_ids = set(state.get("seen_ids", []))
    seen_play_keys = set(state.get("seen_play_keys", []))
    recent_titles = list(state.get("recent_titles", []))

    backups = []
    rejected = state.get("reviewed", {})
    by_game: dict[str, list[CandidateItem]] = defaultdict(list)
    for game_key, gcfg in config.get("games", {}).items():
        label = gcfg["label"]
        # Let a few quieter broadcasts and Caedrel compete when discovery is thin.
        fallback_sources = {"pgl", "blastpremier", "esl_cs", "caedrel"}
        floor = min(3, min_views) if game_key in {"counter_strike", "league_of_legends"} else min_views
        raw_items = fetch_twitch_clips(
            game_key=game_key,
            game_label=label,
            channel_logins=gcfg.get("twitch_channels", []),
            lookback_minutes=lookback_mins,
            min_views=floor,
            dedup_window_seconds=dedup_win,
        )
        raw_items += fetch_reddit_candidates(
            game_key=game_key,
            game_label=label,
            subreddits=gcfg.get("subreddits", []),
        ) if pub.get("reddit_drafts", False) else []

        now_ts = dt.datetime.now(dt.timezone.utc).timestamp()

        def velocity_score(c: CandidateItem) -> float:
            try:
                created_ts = dt.datetime.fromisoformat(c.created_at.replace("Z", "+00:00")).timestamp()
                age_hours = max((now_ts - created_ts) / 3600.0, 0.1)
            except ValueError:
                age_hours = 0.5
            return c.score / age_hours

        raw_items.sort(key=lambda c: (c.score >= min_views, velocity_score(c)), reverse=True)

        # Deduplicate within this batch AND against historical state
        for c in raw_items:
            if review_key(c.item_id) in rejected:
                continue
            if c.item_id in seen_ids:
                continue
            if c.play_key and c.play_key in seen_play_keys:
                continue
            if is_similar_title(c.title, recent_titles):
                continue
            if c.score < min_views:
                if c.creator.casefold() in fallback_sources:
                    backups.append(c)
                continue
            by_game[game_key].append(c)
            seen_ids.add(c.item_id)
            if c.play_key:
                seen_play_keys.add(c.play_key)
            recent_titles.append(c.title)

    # Round-robin across games so CS2 Major views don't crowd out LoL and Fortnite
    balanced: list[CandidateItem] = []
    game_keys = list(config.get("games", {}).keys())
    idx = 0
    while True:
        added_any = False
        for gk in game_keys:
            if idx < len(by_game[gk]):
                balanced.append(by_game[gk][idx])
                added_any = True
        if not added_any:
            break
        idx += 1

    backups.sort(key=lambda c: (c.creator.casefold() == "caedrel", c.score), reverse=True)
    for c in backups:
        if len(balanced) >= min(3, pub.get("max_candidates_per_run", 3)):
            break
        if c.item_id in seen_ids or (c.play_key and c.play_key in seen_play_keys) or is_similar_title(c.title, recent_titles):
            continue
        balanced.append(c)
        seen_ids.add(c.item_id)
        seen_play_keys.add(c.play_key)
        recent_titles.append(c.title)
        print(f"Added low-view candidate from {c.creator}")
    return balanced
