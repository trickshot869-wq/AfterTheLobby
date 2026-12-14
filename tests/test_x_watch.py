from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml
from src.discover import CandidateItem
from src.delivery import Ledger
from src.x_watch import verify

NOW = datetime(2026,12,14,18,tzinfo=timezone.utc)
CFG = yaml.safe_load(Path("config.yaml").read_text(encoding="utf8"))
URL = "https://x.com/PeterbotFN/status/2132328785814983071"


class WatchTests(unittest.TestCase):
    @patch("src.x_watch.requests.get")
    def test_known_source_and_priority(self, get):
        data = dict(url=URL, author_url="https://x.com/PeterbotFN",
                    html='<p>new trio <a>@Tjino9</a> @PabloWingu</p>')
        get.return_value.json.return_value = data
        lead = verify(URL, CFG, NOW)
        self.assertEqual(lead["players"], ["pablo","peterbot","tjino"])
        self.assertNotIn("new trio", json.dumps(lead))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"state").mkdir()
            (root/"state/x_leads.json").write_text(json.dumps([lead]))
            items = [CandidateItem(name,"fortnite","Fortnite","twitch_clip","clip",
                                   "reaction","url",name,40,"") for name in ("Bugha","tjino9")]
            ranked = Ledger(root, CFG, lambda: NOW).rank(items)
            self.assertEqual(ranked[0].creator,"tjino9")
            self.assertEqual(ranked[0].extra["leads"], [lead])
            self.assertFalse(Ledger(root, CFG, lambda: NOW + timedelta(days=7)).leads)
        data["html"] = "<p>trio giveaway #ad</p>"
        self.assertIsNone(verify(URL, CFG, NOW))
        data["author_url"] = "https://x.com/Clix"
        with self.assertRaises(ValueError):
            verify(URL, CFG, NOW)

    @patch("src.x_watch.requests.get")
    def test_untrusted_links(self, get):
        for link in [URL.replace("PeterbotFN","unknown"), URL.replace("x.com","bad.test")]:
            with self.assertRaises(ValueError):
                verify(link, CFG, NOW)
        with self.assertRaises(ValueError):
            verify(URL, CFG, NOW + timedelta(days=7))
        get.assert_not_called()
        get.return_value.headers = {"Location":"https://example.org/"}
        with self.assertRaises(ValueError):
            verify("https://t.co/14uSwn0kUp", CFG, NOW)
        get.assert_called_once()
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
