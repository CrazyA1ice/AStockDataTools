import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import recheck_dec11_sh605033 as R

class Dec11Tests(unittest.TestCase):
    def test_original_receipt_partition(self):
        doc=dict(date=str(R.DAY),expected_stock_days=5578,stock_days_accepted=5577,
            quarantined={R.SYMBOL:R.REASON},rows=5577*241)
        R.partition(doc)
        with self.assertRaisesRegex(ValueError,"DEC11_ORIGINAL_QUARANTINE"):
            R.partition(dict(doc,quarantined={"SH600000":R.REASON}))

    def probe(self,frames,*,allow=False,prior=False,invalid=False):
        with tempfile.TemporaryDirectory() as tmp:
            intent=Path(tmp)/"intent.json"
            if prior:intent.write_text("{}",encoding="utf-8")
            it=iter(frames);downloads=[]
            def validate(rows):
                if invalid:raise ValueError("INVALID_GRID")
            with patch.object(R,"daily_priority_window",return_value=False):
                result=R.fetch_raw(lambda:next(it),lambda:downloads.append(1),
                    lambda f:[f],validate,intent,allow_download=allow)
            self.assertEqual(result[1],len(downloads))
            if downloads:
                self.assertEqual(json.loads(intent.read_text())["symbol"],R.SYMBOL)
            return result

    def test_cache_hit_no_download(self):
        f=SimpleNamespace(empty=False)
        self.assertEqual(self.probe([f],allow=True),([f],0,None))

    def test_cache_miss_single_retry(self):
        f=SimpleNamespace(empty=False)
        self.assertEqual(self.probe([None,f],allow=True),([f],1,None))

    def test_empty_without_permission_or_prior_intent_no_retry(self):
        for kw in ({"allow":False},{"allow":True,"prior":True}):
            with self.subTest(kw=kw):
                self.assertEqual(self.probe([None],**kw),(None,0,"NO_ORIGINAL_OHLCVA_CACHE"))

    def test_nonempty_invalid_grid_not_downloaded(self):
        f=SimpleNamespace(empty=False)
        self.assertEqual(self.probe([f],allow=True,invalid=True),(None,0,"ValueError:INVALID_GRID"))

    def test_priority_before_production_access(self):
        with patch.object(R,"daily_priority_window",return_value=True):
            self.assertEqual(R.run(Path("absent"),Path("absent"),True),75)

if __name__=="__main__":unittest.main()
