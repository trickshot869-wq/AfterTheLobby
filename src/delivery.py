"""Shared submission budget. Persist receipts before attempting the other channel."""
from collections import Counter
from datetime import datetime, timezone
import os
import hashlib
import json
from zoneinfo import ZoneInfo

import requests

from src.publish_buffer import create_post, BufferRejected


def instagram_channel(config):
    if config["publishing"].get("instagram_enabled") is not True:
        return ""
    return os.getenv("BUFFER_IG_CHANNEL_ID", "").strip()


def receipt_key(post_id):
    return hashlib.sha256(post_id.encode()).hexdigest()


class Ledger:
    def __init__(self, root, config, clock=lambda: datetime.now(timezone.utc)):
        self.path = root / "state" / "deliveries.json"
        self.cfg = config["publishing"]
        self.clock = clock
        self.zone = ZoneInfo(self.cfg["timezone"])
        rows = json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else []
        self.rows = [r for r in rows if self.age(r) < 31 * 86400]

    def age(self, row):
        return (self.clock() - datetime.fromisoformat(row["at"])).total_seconds()

    def save(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.rows, indent=2) + "\n", encoding="utf8")
        tmp.replace(self.path)

    def has(self, item, channel):
        return any(r["item"] == item and r["channel"] == channel
                   and r["status"] != "rejected" for r in self.rows)

    def available(self, channel, kind):
        rows = [r for r in self.rows if r["channel"] == channel]
        if sum(self.age(r) < 30 * 86400 for r in rows) >= self.cfg["monthly_submission_limit"]:
            return False
        local = self.clock().astimezone(self.zone)
        today = local.date()
        daily = [r for r in rows if datetime.fromisoformat(r["at"]).astimezone(self.zone).date() == today]
        if len(daily) >= self.cfg[channel + "_daily_max"]:
            return False
        limit = self.cfg[channel + "_" + kind + "_max"]
        if kind == "clip":
            # Release slots gradually. Unused slots remain available later in the day.
            limit = min(limit, 1 + (local.hour * 60 + local.minute) * limit // 1440)
        if sum(r["kind"] == kind for r in daily) >= limit:
            return False
        gap = self.cfg[channel + "_min_spacing_minutes"] * 60
        return not any(self.age(r) < gap and r["status"] != "rejected" for r in rows)

    def recent(self):
        return [r for r in self.rows if r["kind"] == "clip" and r["channel"] == "x"
                and not r["draft"] and r["status"] != "rejected" and self.age(r) < 7 * 86400]

    def rank(self, candidates):
        history = self.recent()
        counts = Counter(r["game"] for r in history)
        targets = self.cfg["game_targets"]

        streak = [r for r in history if self.age(r) < 6 * 3600]

        def allowed(c):
            for key, value, limit in (
                ("creator", c.creator.casefold(), self.cfg["max_same_creator_consecutive"]),
                ("game", c.game_key, self.cfg["max_same_game_consecutive"]),
            ):
                if len(streak) >= limit and all(r[key] == value for r in streak[-limit:]):
                    return False
            return True

        # Stable sort preserves the discovery velocity ranking within each game.
        return sorted((c for c in candidates if allowed(c)),
                      key=lambda c: counts[c.game_key] - targets[c.game_key] * (len(history) + 1))

    def submit(self, channel, channel_id, item, game, kind, text, url, media, draft,
               creator="", opener=""):
        if self.has(item, channel) or not self.available(channel, kind):
            return False
        row = dict(at=self.clock().isoformat(), item=item, channel=channel, game=game,
                   kind=kind, creator=creator.casefold(), opener="" if draft else opener, draft=draft,
                   status="unknown")
        self.rows.append(row)
        self.save()
        try:
            result = create_post(channel_id, text, url, media, draft, is_instagram=channel == "ig")
        except BufferRejected:
            row["status"] = "rejected"
            self.save()
            print(f"Buffer rejected {channel} / {item}")
            return False
        except (requests.RequestException, RuntimeError, KeyError, ValueError, TypeError):
            print(f"Unknown delivery for {channel} / {item}. Check Buffer before retrying.")
            return False
        post = result["post"]
        row.update(status=post["status"], receipt=receipt_key(post["id"]))
        self.save()
        print(f"Buffer {channel} / {item}: {row['status']}")
        return True
