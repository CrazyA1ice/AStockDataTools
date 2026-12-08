"""Owner-pinned October guard rejects unrelated historical modifications."""
import copy
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market_month_storage as S

class OctoberGuardTests(unittest.TestCase):
    def original(self):
        return {"minute_grid_contract":S.PAID_241_OCT_EXCEPTION_CONTRACT,
                "legacy_240_exceptions":[list(k) for k in S.OCT_LEGACY_EXCEPTIONS],
                "native_241_stockdays":89975,"rows":21685175,
                "previous_sha256":S.OCT_PRE_REPAIR_SHA,
                "sha256":S.OCT_EXACT_APPEND_BASE_SHA,
                "sources":["PAID241_REPAIR:"+S.OCT_REPAIR_SOURCE_SHA]}
    def appended(self):
        e=self.original()
        e.update(sha256=S.OCT_EXACT_APPEND_NEW_SHA,native_241_stockdays=94138,rows=22688458,
                 october_exact_append={"format":"october_exact_append_v1",
                     "base_sha256":S.OCT_EXACT_APPEND_BASE_SHA,"new_sha256":S.OCT_EXACT_APPEND_NEW_SHA,
                     "patch_receipt_sha256":S.OCT_EXACT_APPEND_PATCH_SHA,
                     "stockdays":4163,"backup":"verified-backup"})
        e["sources"].append("EXACT_GAP_APPEND:"+S.OCT_EXACT_APPEND_PATCH_SHA)
        return e
    def test_original_and_exact_append_only(self):
        self.assertTrue(S.accepted_historical_contract("2026-10",self.original()))
        self.assertTrue(S.accepted_historical_contract("2026-10",self.appended()))
        self.assertFalse(S.accepted_historical_contract("2026-11",self.appended()))
    def test_row_count_source_and_legacy_mutations_rejected(self):
        e=self.appended()
        for field,bad in (("rows",22688459),("native_241_stockdays",94139),
                          ("sha256","different"),("legacy_240_exceptions",[]),
                          ("previous_sha256","different"),("sources",[])):
            changed=copy.deepcopy(e);changed[field]=bad
            self.assertFalse(S.accepted_historical_contract("2026-10",changed),field)
        for field in ("base_sha256","new_sha256","patch_receipt_sha256","stockdays","backup"):
            changed=copy.deepcopy(e);changed["october_exact_append"][field]=None
            self.assertFalse(S.accepted_historical_contract("2026-10",changed),field)
    def test_no_general_240_fallback(self):
        self.assertFalse(S.accepted_historical_contract("2026-10",{"minute_grid_contract":S.PAID_241_OCT_EXCEPTION_CONTRACT}))
        e=self.original();e["rows"]+=241;e["native_241_stockdays"]+=1
        self.assertFalse(S.accepted_historical_contract("2026-10",e))

if __name__=="__main__":unittest.main()
