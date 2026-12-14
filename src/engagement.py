"""Read-only snapshot. Metrics and copy stay local, outside version control."""
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import os
from statistics import median

from src.delivery import receipt_key
from src.publish_buffer import _graphql

ROOT = Path(__file__).resolve().parents[1]
QUERY = """
query Recent($input: PostsInput!, $after: String) {
  posts(input: $input, first: 50, after: $after) {
    edges { node { id sentAt externalLink text metricsUpdatedAt metrics { type value } } }
    pageInfo { hasNextPage endCursor }
  }
}
"""


def snapshot(receipts):
    orgs = _graphql("{account {organizations {id}}}")["account"]["organizations"]
    by_id = {r["receipt"]: r for r in receipts if "receipt" in r}
    now = datetime.now(timezone.utc)
    for org in orgs:
        linked = _graphql(
            "query Linked($id: OrganizationId!) {channels(input:{organizationId:$id}) {id}}",
            {"id": org["id"]},
        )["channels"]
        for channel in ("x", "ig"):
            cid = os.getenv(f"BUFFER_{channel.upper()}_CHANNEL_ID", "").strip()
            if cid not in {c["id"] for c in linked}:
                continue
            variables = {"input": {"organizationId": org["id"],
                                    "filter": {"channelIds": [cid], "status": ["sent"]},
                                    "sort": [{"field": "createdAt", "direction": "desc"}]}}
            for _ in range(4):
                page = _graphql(QUERY, variables)["posts"]
                for edge in page["edges"]:
                    node = edge["node"]
                    if not node.get("sentAt"):
                        continue
                    age = (now - datetime.fromisoformat(node["sentAt"])).total_seconds() / 3600
                    receipt = by_id.get(receipt_key(node["id"]), {})
                    yield dict(channel=channel, game=receipt.get("game", "unclassified"),
                               creator=receipt.get("creator"), kind=receipt.get("kind"), lane=receipt.get("lane"),
                               duration=receipt.get("duration"), story_id=receipt.get("story_id"),
                               url=node.get("externalLink"), text=node["text"], sent=node["sentAt"],
                               age_hours=round(age, 2), updated=node.get("metricsUpdatedAt"),
                               metrics={m["type"]: m["value"] for m in node.get("metrics") or []})
                if not page["pageInfo"]["hasNextPage"]:
                    break
                variables["after"] = page["pageInfo"]["endCursor"]


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        if 72 <= row["age_hours"] < 168 and row["updated"]:
            groups[(row["channel"], row["game"], row["kind"])].append(row["metrics"])
    summary = []
    for (channel, game, kind), group in groups.items():
        medians = {}
        for metric in ("impressions", "reach", "views", "reactions", "comments", "reposts",
                       "shares", "saves", "engagementRate", "averageTimeWatched"):
            values = [m[metric] for m in group if metric in m]
            if values:
                medians[metric] = {"median": median(values), "n": len(values)}
        summary.append(dict(channel=channel, game=game, kind=kind, medians=medians))
    return summary


def main():
    path = ROOT / "state" / "deliveries.json"
    receipts = json.loads(path.read_text()) if path.exists() else []
    rows = list(snapshot(receipts))
    if not rows:
        raise SystemExit("No sent posts returned. Check Buffer channels and permissions.")
    now = datetime.now(timezone.utc)
    dest = ROOT / ".v4-reports" / now.strftime("%Y%m%dT%H%M%SZ.json")
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(dict(as_of=now.isoformat(), posts=rows,
                                    summary_72h_to_7d=summarize(rows)), indent=2), encoding="utf8")
    print(f"Saved {len(rows)} posts in {dest}")


if __name__ == "__main__":
    main()
