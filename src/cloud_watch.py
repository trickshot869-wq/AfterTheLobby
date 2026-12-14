"""Read public profiles and news citations. Only X-verified metadata reaches the ledger."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import re

import requests
import yaml

from src.stories import ROOT, names, recent
from src.x_watch import ingest, MOVE, REACTION, ROSTER, STATUS, RESULT, SPAM

HEADERS = {"User-Agent": "AfterTheLobby/4.2 RSS reader"}


def timeline(handle, cfg):
    account = cfg.get("x_ids", {}).get(handle)
    paths = [(handle, "&with_replies=1"), (f"id:{account}" if account else handle, "")]
    for lookup, suffix in paths:
        try:
            r = requests.get(f"https://api.fxtwitter.com/2/profile/{lookup}/statuses?count=30{suffix}",
                             headers=HEADERS, timeout=8)
            if r.status_code == 429:
                break
            r.raise_for_status()
            posts = r.json()["results"]
            links = []
            owned = 0
            for p in posts:
                match = STATUS.fullmatch(p.get("url", ""))
                if not match or match[1].lower() != handle.lower():
                    continue
                author = (p.get("author") or {}).get("id")
                if account and author and str(author) != str(account):
                    continue
                owned += 1
                text = p.get("text") or ""
                if SPAM.search(text) or (RESULT.search(text) and not REACTION.search(text)
                                         and not ROSTER.search(text)):
                    continue
                if (ROSTER.search(text) or MOVE.search(text) or REACTION.search(text)
                        or set(names(text, cfg["players"])) - {cfg["x_watch"][handle]}):
                    links.append(f"https://x.com/{handle}/status/{match[2]}")
            if owned:
                return True, links
        except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError):
            continue
    return False, []


def citations(stories, cfg):
    allowed = {h.lower() for h in cfg["x_watch"]} | {"userisstack", "fncompreport"}
    for story in stories[:5]:
        if not re.fullmatch(r"https://fortnitepost\.com/article/\d+", story["url"]):
            continue
        try:
            r = requests.get(story["url"], timeout=8, headers=HEADERS, allow_redirects=False)
            if r.status_code != 200:
                continue
            for author, sid in re.findall(r"https://(?:x|twitter)\.com/(\w{1,15})/status/(\d{18,19})\b", r.text):
                if author.lower() in allowed:
                    yield f"https://x.com/{author}/status/{sid}"
        except requests.RequestException:
            continue


def run(root=ROOT):
    cfg = yaml.safe_load((root/"config.yaml").read_text(encoding="utf8"))
    now = datetime.now(timezone.utc)
    stories = recent(json.loads((root/"state/stories.json").read_text(encoding="utf8")), now)
    handles = list(cfg["x_watch"])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda h: timeline(h, cfg), handles))
    online = [h for h, (ok, _) in zip(handles, results) if ok]
    links = {link for _, batch in results for link in batch}
    cited = set(citations(stories, cfg))
    ordered = sorted(links | cited, key=lambda u: int(u.split("/")[-1]), reverse=True)
    path = root/"state/x_leads.json"
    known = {s["url"].split("/")[-1] for s in json.loads(path.read_text(encoding="utf8"))} if path.exists() else set()
    pending = [u for u in ordered if u.split("/")[-1] not in known]
    added = ingest(pending[:40], root)
    summary = f"{len(online)}/{len(handles)} timelines, {len(links)} candidates, {len(cited)} citations, {added} new"
    print(summary, online)
    if len(online) < len(handles):
        print("::warning::Unavailable timelines: " + ", ".join(h for h in handles if h not in online))
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("coverage="+summary, file=out)
    if not online and not cited:
        raise RuntimeError("No timelines or public citations available")


if __name__ == "__main__":
    run()
