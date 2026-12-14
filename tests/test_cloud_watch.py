from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

import yaml
from src import main
from src.cloud_watch import timeline
from src.delivery import Ledger
from src.discover import CandidateItem
from src.verify import VerifiedDraft

CFG = yaml.safe_load(Path("config.yaml").read_text(encoding="utf8"))
URL = "https://x.com/PeterbotFN/status/2132328785814983071"


class CloudTests(TestCase):
    @patch("src.cloud_watch.requests.get")
    def test_numeric_fallback_and_author(self, get):
        first = Mock()
        first.json.return_value = {"results":[]}
        second = Mock()
        post = {"url":URL,"text":"new trio with @Tjino9"}
        second.json.return_value = {"results":[post, dict(post, author={"id":"99"}),
            dict(post, url=URL.replace("PeterbotFN","someone")),dict(post,text="hello")]}
        get.side_effect = [first,second]
        self.assertEqual(timeline("PeterbotFN", CFG), (True,[URL]))
        self.assertIn("id:1223449505363787776",get.call_args.args[0])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root/"state").mkdir()
        self.now = datetime(2026,12,14,20,tzinfo=timezone.utc)
        self.lead = dict(at=self.now.isoformat(),url=URL,topic="roster lead",players=["peterbot","tjino"])
        (self.root/"state/x_leads.json").write_text(json.dumps([self.lead]))
        self.ledger = Ledger(self.root,CFG,lambda:self.now)
        self.api = self.enterContext(patch("src.delivery.create_post"))
        self.api.return_value = {"post":{"id":"id","status":"sending"}}
        for i in range(2):
            self.assertTrue(self.ledger.submit("x","chan",str(i),"counter_strike","clip","body","url","video",False))
            self.now += timedelta(hours=1)
        c = CandidateItem("new","fortnite","Fortnite","twitch_clip","clip","trio","url","Peterbot",50,"")
        self.draft = VerifiedDraft(c,True,"","Trio","Peterbot joins Tjino","",False,
            quality=94,lane="fortnite_story",story_id=URL.split("/")[-1],roster_change=True)

    def send(self):
        d = self.draft
        return self.ledger.submit("x","chan",d.candidate.item_id,"fortnite","clip",d.x_text,
            "url","video",False,lane=d.lane,story_id=d.story_id,exception=d)

    def test_only_one_extra_persisted(self):
        self.assertFalse(self.ledger.available("x","clip"))
        self.assertFalse(self.ledger.available("x","result",extra=True))
        self.assertTrue(self.send())
        self.now += timedelta(hours=1)
        other = Ledger(self.root,CFG,lambda:self.now)
        other.leads.append(dict(self.lead,url=URL+"9"))
        self.assertTrue(other.rows[-1]["extra"])
        self.assertFalse(other.available("x","clip",extra=True))
        self.assertEqual(self.api.call_count,3)

    def test_after_cap_only_reviewed_change_reaches_upload(self):
        (self.root/"config.yaml").write_text(yaml.safe_dump(CFG))
        self.enterContext(patch.dict("os.environ", BUFFER_X_CHANNEL_ID="channel"))
        for key, value in dict(ROOT=self.root, Ledger=Mock(return_value=self.ledger),
                               discover_all=Mock(return_value=[self.draft.candidate]),
                               download_clip=Mock(), render_vertical_reel=Mock(),
                               select_highlight=Mock(return_value=self.draft)).items():
            self.enterContext(patch.object(main,key,value))
        upload = self.enterContext(patch.object(main,"upload_media",return_value="url"))
        self.enterContext(patch.object(main,"audit_render"))
        self.draft.roster_change = False
        main.run_pipeline()
        upload.assert_not_called()
        self.draft.roster_change = True
        main.run_pipeline()
        upload.assert_called_once()
        self.assertTrue(self.ledger.rows[-1]["extra"])
        self.assertEqual(self.api.call_count,3)

    def test_vetoes(self):
        for key, bad in [("roster_change",False),("quality",92),("lane","fortnite_play"),
                         ("verified",False),("story_id","unknown"),("x_text","Peterbot reacts")]:
            with self.subTest(key=key),patch.object(self.draft,key,bad):
                self.assertFalse(self.send())
        self.ledger.leads[0]["topic"] = "report"
        self.assertFalse(self.send())
        self.ledger.leads[0]["topic"] = "roster lead"
        self.ledger.rows[-1]["roster_players"] = ["tjino","peterbot"]
        self.assertFalse(self.send())
        self.ledger.rows[-1].pop("roster_players")
        self.now -= timedelta(minutes=30)
        self.assertFalse(self.send())
        self.ledger.leads[0]["at"] = (self.now - timedelta(hours=12)).isoformat()
        self.assertFalse(self.ledger.breaking_ok(self.draft))
        self.assertEqual(self.api.call_count,2)
