"""Weekly bounded selection signals. Raw analytics remain in memory."""
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo
import math
import re

from src.engagement import snapshot

ROOT = Path(__file__).resolve().parents[1]
LANES = ("fortnite_story", "fortnite_play", "league_of_legends", "counter_strike")


def signals(rows):
    groups = defaultdict(list)
    for p in rows:
        if p["channel"] != "x" or not 72 <= p["age_hours"] < 28 * 24 or not p["updated"]:
            continue
        m = p["metrics"]
        views = m.get("impressions")
        if not isinstance(views, (int, float)) or not math.isfinite(views) or views < 0:
            continue
        lane = p.get("lane")
        if lane not in LANES:
            continue
        actions = sum((m.get(k) or 0) for k in ("reactions", "comments", "reposts"))
        # Smooth tiny samples. A huge post contributes only one observation to a median.
        value = math.log1p(views) + min(0.5, 10 * actions / (views + 50))
        groups["all"].append(value)
        groups[lane].append(value)
        if p.get("duration"):
            length = "short" if p["duration"] <= 15 else "long"
            groups["duration:" + length].append(value)
        if p.get("sent"):
            hour = datetime.fromisoformat(p["sent"]).astimezone(ZoneInfo("America/New_York")).hour
            groups["hour:" + str(hour // 6 * 6)].append(value)
        if p.get("story_id"):
            groups["roster-linked"].append(value)
        groups["caption:" + ("question" if "?" in p.get("text", "") else "statement")].append(value)
        creator = (p.get("creator") or "").casefold()
        if re.fullmatch("[a-z0-9_]{2,30}", creator):
            groups["creator:" + creator].append(value)
    if len(groups["all"]) < 8:
        return {}
    center = median(groups.pop("all"))
    return {key: round(max(0.85, min(1.15, 1 + (median(values) - center) * 0.12)), 3)
            for key, values in groups.items() if len(values) >= 4}


def main(root=ROOT, check=False):
    ledger = json.loads((root/"state/deliveries.json").read_text(encoding="utf8"))
    posts = [p for p in snapshot(ledger) if p["channel"] == "x"]
    if not posts or not any(p["updated"] and "impressions" in p["metrics"] for p in posts):
        raise RuntimeError("No refreshed X impressions returned. Keeping prior preferences.")
    weights = signals(posts)
    if not check:
        path = root/"state/preferences.json"
        path.write_text(json.dumps(dict(as_of=datetime.now(timezone.utc).isoformat(),
                                        weights=weights), indent=2, sort_keys=True) + "\n")
    print("Buffer read succeeded. " + ("Updated preferences." if weights else "Collecting more labeled posts."))


if __name__ == "__main__":
    main()
