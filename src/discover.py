"""Discover top tournament clips from Twitch and trending posts/memes from Reddit."""

from __future__ import annotations

import datetime as dt
import json
import os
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
    extra: dict[str, Any] = field(default_factory=dict)


def load_seen_ids(state_path: Path) -> set[str]:
    if not state_path.exists():
        return set()
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return set(data.get("seen_ids", []))


def save_seen_ids(state_path: Path, seen_ids: set[str], max_keep: int = 1000) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = sorted(seen_ids)[-max_keep:]
    state_path.write_text(json.dumps({"seen_ids": trimmed}, indent=2), encoding="utf-8")


def get_twitch_app_token(client_id: str, client_secret: str) -> str:
    resp = requests.post(
        "https://id.twitch.tv/oauth2/token",
        params={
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
    lookback_hours: int = 12,
    min_views: int = 500,
) -> list[CandidateItem]:
    client_id = os.getenv("TWITCH_CLIENT_ID", "").strip()
    client_secret = os.getenv("TWITCH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret or not channel_logins:
        return []

    token = get_twitch_app_token(client_id, client_secret)
    headers = {"Client-Id": client_id, "Authorization": f"Bearer {token}"}

    # Resolve broadcaster IDs in a single batched call
    users_resp = requests.get(
        "https://api.twitch.tv/helix/users",
        headers=headers,
        params=[("login", login) for login in channel_logins],
        timeout=20,
    )
    users_resp.raise_for_status()
    broadcasters = users_resp.json().get("data", [])

    started_at = (
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=lookback_hours)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    items: list[CandidateItem] = []
    for b in broadcasters:
        clips_resp = requests.get(
            "https://api.twitch.tv/helix/clips",
            headers=headers,
            params={
                "broadcaster_id": b["id"],
                "started_at": started_at,
                "first": 10,
            },
            timeout=20,
        )
        clips_resp.raise_for_status()
        for clip in clips_resp.json().get("data", []):
            views = int(clip.get("view_count", 0))
            if views < min_views:
                continue
            items.append(
                CandidateItem(
                    item_id=f"twitch:{clip['id']}",
                    game_key=game_key,
                    game_label=game_label,
                    source="twitch_clip",
                    kind="clip",
                    title=clip.get("title", "").strip(),
                    url=clip.get("url", ""),
                    creator=clip.get("broadcaster_name", b.get("display_name", "")),
                    score=views,
                    created_at=clip.get("created_at", ""),
                    extra={
                        "duration": clip.get("duration", 0),
                        "thumbnail_url": clip.get("thumbnail_url", ""),
                    },
                )
            )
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
        resp = requests.get(
            f"https://www.reddit.com/r/{sub}/hot.json",
            headers=headers,
            params={"limit": limit},
            timeout=20,
        )
        if resp.status_code != 200:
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


def discover_all(config: dict[str, Any], seen_ids: set[str]) -> list[CandidateItem]:
    pub = config.get("publishing", {})
    lookback = int(pub.get("lookback_hours", 12))
    min_views = int(pub.get("min_clip_views", 500))

    candidates: list[CandidateItem] = []
    for game_key, gcfg in config.get("games", {}).items():
        label = gcfg["label"]
        candidates.extend(
            fetch_twitch_clips(
                game_key=game_key,
                game_label=label,
                channel_logins=gcfg.get("twitch_channels", []),
                lookback_hours=lookback,
                min_views=min_views,
            )
        )
        candidates.extend(
            fetch_reddit_candidates(
                game_key=game_key,
                game_label=label,
                subreddits=gcfg.get("subreddits", []),
            )
        )

    fresh = [c for c in candidates if c.item_id not in seen_ids]
    fresh.sort(key=lambda c: c.score, reverse=True)
    return fresh
