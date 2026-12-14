"""Turn public X links found by the search watch into limited discovery metadata."""
from datetime import datetime, timezone, timedelta
from html import unescape
import json
from pathlib import Path
import re
import sys

import requests
import yaml

from src.stories import names, recent, ROSTER

ROOT = Path(__file__).resolve().parents[1]
STATUS = re.compile(r"https://(?:www\.)?(?:x|twitter)\.com/(\w{1,15})/status/(\d{18,19})(?:[/?#].*)?", re.I)
MOVE = re.compile(r"\b(lft|lf[12d]|looking for|free agent|team(?:mate)?s?|playing with|signed|replac\w*|parted ways|dropped|split|w/|disband\w*)\b", re.I)
REACTION = re.compile(r"\b(snak\w*|beef|scrims?|drama|blocked|kicked|lied|house|betray\w*|moving|na east|nae|left me|explain\w*|response|respond\w*|never told)\b", re.I)
SPAM = re.compile(r"\b(giveaway|gambl\w*|casino|slots?|betting|sponsored|crypto|promo|raffle)\b|#ad\b", re.I)
LOOKING = re.compile(r"\b(lft|lf[12dt]|looking for|free agent|need [12])\b", re.I)
RESULT = re.compile(r"\b(\d+(st|nd|rd|th)|placed|earned|earnings)\b", re.I)


def resolve(link):
    if re.fullmatch(r"https://t\.co/[a-zA-Z0-9]{6,16}", link):
        # Only inspect the redirect. Never request arbitrary destinations.
        link = requests.get(link, allow_redirects=False, timeout=8).headers.get("Location", "")
    match = STATUS.fullmatch(link)
    if not match:
        raise ValueError("No canonical post link")
    return match.groups()


def verify(link, config, now):
    handle, sid = resolve(link)
    watched = {k.lower(): v for k, v in config["x_watch"].items()}
    actor = watched.get(handle.lower())
    reporter = handle.lower() in {"userisstack", "fncompreport"}
    if not actor and not reporter:
        raise ValueError("Unwatched account")
    stamp = datetime.fromtimestamp(((int(sid) >> 22) + 1288834974657) / 1000, timezone.utc)
    if not timedelta(0) <= now - stamp < timedelta(days=7):
        raise ValueError("Outside seven-day window")
    r = requests.get("https://publish.twitter.com/oembed",
                     params={"url": f"https://twitter.com/{handle}/status/{sid}"}, timeout=12)
    r.raise_for_status()
    data = r.json()
    original = STATUS.fullmatch(data["url"])
    if (not original or original[1].lower() != handle.lower() or original[2] != sid
            or not re.fullmatch(r"https://(?:twitter|x)\.com/" + re.escape(handle) + "/?",
                                data["author_url"], re.I)):
        raise ValueError("Unexpected post or author")
    body = re.search(r"<p\b[^>]*>(.*?)</p>", data["html"], re.S | re.I)
    if not body:
        raise ValueError("No post body")
    text = unescape(re.sub(r"<[^>]+>", " ", body[1]))
    if SPAM.search(text) or text.strip().startswith("RT @"):
        return None
    others = set(names(text, config["players"])) - {actor}
    if reporter:
        if len(others) < 2:
            return None
        topic = "report"
    elif LOOKING.search(text):
        topic = "team search"
    elif RESULT.search(text) and not REACTION.search(text) and not ROSTER.search(text):
        return None
    elif ROSTER.search(text) or MOVE.search(text) or len(others) >= 2:
        topic = "roster lead"
    elif REACTION.search(text) or others:
        topic = "interaction"
    else:
        return None
    return dict(at=stamp.isoformat(), url=f"https://x.com/{original[1]}/status/{sid}",
                title=f"Unconfirmed X {topic} from @{original[1]}", topic=topic,
                players=sorted(others | ({actor} if actor else set())))


def ingest(links, root=ROOT):
    cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf8"))
    now = datetime.now(timezone.utc)
    path = root / "state/x_leads.json"
    prior = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
    rows = {s["url"].split("/")[-1]: s for s in recent(prior, now)}
    added = 0
    for link in links:
        if link.split("/")[-1] in rows:
            continue
        try:
            row = verify(link, cfg, now)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            print("Skipped link:", type(exc).__name__, str(exc)[:120])
            continue
        if row:
            added += 1
            rows[row["url"].split("/")[-1]] = row
            print(row["url"], row["topic"])
    current = sorted(rows.values(), key=lambda s: s["at"], reverse=True)[:80]
    if current != prior:
        path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf8")
    print(len(current), "active X leads")
    return added


if __name__ == "__main__":
    ingest(sys.argv[1:])
