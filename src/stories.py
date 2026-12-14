"""Read public Fortnite competitive leads. Treat headlines as leads, never confirmation."""
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]
FEED = "https://fortnitepost.com/rss.xml"
TOPIC = re.compile(r"\b(trios?|duos?|rosters?|lf[td]|signed|joins?|splits?|dropped|leaves?|"
                   r"teaming|transfers?|scrims?|content house|fncs|na east|nae|moves? to na)\b", re.I)
ROSTER = re.compile(r"\b(trios?|duos?|rosters?|lf[td]|signed|joins?|splits?|dropped|leaves?|teaming|transfers?)\b", re.I)


def names(text, aliases):
    return sorted(key for key, terms in aliases.items()
                  if any(re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", text, re.I) for t in terms))


def recent(rows, now):
    return [r for r in rows if timedelta(0) <= now - datetime.fromisoformat(r["at"]) < timedelta(days=7)]


def collect(xml, previous, aliases, now):
    root = ET.fromstring(xml)
    if not root.findall("./channel/item"):
        raise ValueError("No RSS items")
    stories = {r["url"]: r for r in recent(previous, now)}
    for item in root.findall("./channel/item"):
        link = item.findtext("link", "").strip()
        if not re.fullmatch(r"https://fortnitepost\.com/article/\d+", link):
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate", "")).astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        stories.pop(link, None)  # Re-evaluate corrected headlines.
        title = " ".join(item.findtext("title", "").split())[:200]
        text = title + " " + item.findtext("description", "")[:600]
        players = names(text, aliases)
        if not TOPIC.search(text) or not (players or re.search(r"\b(fncs|esports|competitive|rosters?|scrims?)\b", title, re.I)):
            continue
        stories[link] = dict(at=date.isoformat(), url=link, title=title, players=players,
                             topic="roster" if ROSTER.search(text) else "competition")
    return sorted(recent(stories.values(), now), key=lambda r: r["at"], reverse=True)[:50]


def refresh(root=ROOT):
    config = yaml.safe_load((root/"config.yaml").read_text(encoding="utf8"))
    path = root/"state/stories.json"
    previous = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
    response = requests.get(FEED, timeout=20, headers={"User-Agent": "AfterTheLobby/4.2 RSS reader"})
    response.raise_for_status()
    rows = collect(response.content, previous, config["players"], datetime.now(timezone.utc))
    path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")
    print(f"{len(rows)} current Fortnite leads")


def classify(candidate, stories, aliases):
    if candidate.game_key != "fortnite":
        return candidate.game_key
    actors = set(names(candidate.creator, aliases))
    mentioned = set(names(candidate.title, aliases))
    matched = [s for s in stories if (actors | mentioned).intersection(s["players"])]
    candidate.extra["leads"] = matched[:3]
    # A source being in the news doesn't make its ordinary gameplay news.
    if TOPIC.search(candidate.title) or mentioned - actors or matched:
        return "fortnite_story"
    return "fortnite_play"


if __name__ == "__main__":
    refresh()
