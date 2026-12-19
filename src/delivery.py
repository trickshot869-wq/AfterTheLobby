"""Shared submission budget. Persist receipts before attempting the other channel."""
from collections import Counter
from datetime import datetime, timezone
import os
import hashlib
import json
from zoneinfo import ZoneInfo

import requests

from src.stories import classify, recent, names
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
        self.aliases = config.get("players", {})

        def state(name, default):
            path = root / "state" / name
            return json.loads(path.read_text(encoding="utf8")) if path.exists() else default

        self.leads = recent(state("stories.json", []), clock())
        self.leads.extend(recent(state("x_leads.json", []), clock()))
        self.leads.sort(key=lambda row: datetime.fromisoformat(row["at"]), reverse=True)
        pref = state("preferences.json", {})
        self.weights = {}
        if pref.get("as_of") and 0 <= (clock() - datetime.fromisoformat(pref["as_of"])).total_seconds() < 14 * 86400:
            self.weights = pref["weights"]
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

    def breaking_leads(self):
        used = {r.get("story_id") for r in self.recent()}
        return [s for s in self.leads if s["topic"] in ("roster", "roster lead")
                and len(s["players"]) >= 2 and 0 <= self.age(s) < 12 * 3600
                and s["url"].split("/")[-1] not in used]

    def breaking_ok(self, draft):
        if (draft.lane != "fortnite_story" or draft.quality < 93 or not draft.verified
                or draft.roster_change is not True or not draft.story_id):
            return False
        people = set(names(draft.x_text.split("\n\nVia ")[0], self.aliases))
        for lead in self.breaking_leads():
            shared = people.intersection(lead["players"])
            if lead["url"].split("/")[-1] != draft.story_id or len(shared) < 2:
                continue
            return not any(len(shared.intersection(r.get("roster_players", []))) >= 2
                           for r in self.recent() if self.age(r) < 86400)
        return False

    def available(self, channel, kind, *, extra=False):
        rows = [r for r in self.rows if r["channel"] == channel]
        if sum(self.age(r) < 30 * 86400 for r in rows) >= self.cfg["monthly_submission_limit"]:
            return False
        local = self.clock().astimezone(self.zone)
        today = local.date()
        daily = [r for r in rows if datetime.fromisoformat(r["at"]).astimezone(self.zone).date() == today]
        if extra:
            if (channel != "x" or kind != "clip" or self.cfg.get("x_roster_extra") != 1
                    or len(daily) != self.cfg["x_daily_max"] or any(r.get("extra") for r in daily)
                    or not self.breaking_leads()):
                return False
        elif len(daily) >= self.cfg[channel + "_daily_max"]:
            return False
        limit = self.cfg[channel + "_" + kind + "_max"]
        if kind == "clip":
            # Release slots gradually. Unused slots remain available later in the day.
            limit = min(limit, 1 + (local.hour * 60 + local.minute) * limit // 1440)
        if not extra and sum(r["kind"] == kind for r in daily) >= limit:
            return False
        gap = self.cfg[channel + "_min_spacing_minutes"] * 60
        return not any(self.age(r) < gap and r["status"] != "rejected" for r in rows)

    def recent(self):
        return [r for r in self.rows if r["kind"] == "clip" and r["channel"] == "x"
                and not r["draft"] and r["status"] != "rejected" and self.age(r) < 7 * 86400]

    def rank(self, candidates):
        history = self.recent()
        counts = Counter(r.get("lane", r["game"]) for r in history)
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

        def priority(c):
            lane = classify(c, self.leads, self.aliases)
            creator = c.creator.casefold()
            factor = self.weights.get(lane, 1) * self.weights.get("creator:" + creator, 1)
            factor = max(0.8, min(1.2, factor))
            target = targets[lane] * factor * (1 + len(history))
            boost = 0.4 if creator == "caedrel" else 0
            if lane == "fortnite_story" and self.aliases and c.extra.get("leads"):
                boost += self.weights.get("story-linked", 1) - 1
            if c.extra.get("leads"):
                # A week-old interaction alone should not outrank a fresh story.
                fresh = any(self.age(s) < 24 * 3600 for s in c.extra["leads"])
                boost += 0.35 if fresh else 0.05
                if any(player in c.title.casefold() for s in c.extra["leads"] for player in s["players"]):
                    boost += 0.25
            return target - counts[lane] + boost

        # Give each category a turn before reviewing more from the same one.
        pool = sorted((c for c in candidates if allowed(c)), key=priority, reverse=True)
        first, more, seen = [], [], set()
        for c in pool:
            lane = classify(c, self.leads, self.aliases)
            (more if lane in seen else first).append(c)
            seen.add(lane)
        return first + more

    def submit(self, channel, channel_id, item, game, kind, text, url, media, draft,
               creator="", opener="", lane="", story_id="", duration=None, *, exception=None):
        if exception is not None and (draft or game != "fortnite" or lane != exception.lane
                or item != exception.candidate.item_id or story_id != exception.story_id
                or text != exception.x_text or not self.breaking_ok(exception)):
            return False
        if self.has(item, channel) or not self.available(channel, kind, extra=exception is not None):
            return False
        row = dict(at=self.clock().isoformat(), item=item, channel=channel, game=game,
                   kind=kind, creator=creator.casefold(), opener="" if draft else opener, draft=draft,
                   status="unknown")
        if lane:
            row["lane"] = lane
            row["duration"] = duration
        if story_id:
            row["story_id"] = story_id
        if lane == "fortnite_story":
            row["roster_players"] = names(text.split("\n\nVia ")[0], self.aliases)
        if exception is not None:
            row["extra"] = True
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
