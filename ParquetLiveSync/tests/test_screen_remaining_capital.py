import sys,unittest
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import screen_remaining_capital as R

class RemainingTests(unittest.TestCase):
    def test_grouping_excludes_all_prior_and_nonkey_conflicts(self):
        pending={f"{i:06d}.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",
            detail="table=Capital scoped_m_quarter_proof=REPORT_KEYS_ADDED_OR_REMOVED")
            for i in range(160)}
        pending["600001.SH"]=dict(reason="SOURCE_HISTORY_CONFLICT",
            detail="table=Capital scoped_m_quarter_proof=BUSINESS_OR_DATE_FIELD_CHANGED")
        pending["600002.SH"]=dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Top10Holder")
        state=dict(format="qmt_financial_cache_import_v1",pending=pending)
        excluded={f"{i:06d}.SZ" for i in range(11)}
        groups=R.groups_for(state,excluded)
        self.assertEqual([len(g) for g in groups],[10]*14+[9])
        self.assertEqual(len(set(sum(groups,[]))),149)
        self.assertFalse(set(sum(groups,[]))&excluded)
        self.assertEqual(groups,R.groups_for(state,excluded))
    def test_mixed_and_capital_classification(self):
        base={"Capital":("2026-11-18",Counter(a=1)),"HolderNum":("2026-11-18",Counter(b=1))}
        info=dict(status="CAPITAL_EXTENSION_OTHER_ADDITIONS_REVIEW",other_table_additions={"HolderNum":1})
        self.assertEqual(R.candidate_status(info,base,{}),"PRIVATE_MIXED_CANDIDATE")
        self.assertEqual(R.candidate_status(dict(status="PRIVATE_EXTENSION_CANDIDATE",other_table_additions={}),base,{}),"PRIVATE_CAPITAL_CANDIDATE")
        self.assertEqual(R.candidate_status(info,{**base,"HolderNum":(R.ASOF,Counter(b=1))},{}),"SAME_DAY_OR_MISSING_BASELINE_BLOCKED")
        self.assertEqual(R.candidate_status(info,{**base,"Capital":("2026-12-16",Counter(a=1))},{}),"FUTURE_BASELINE_BLOCKED")
        self.assertEqual(R.candidate_status(dict(status="OTHER_TABLE_CONFLICT_BLOCKED"),base,{}),"OTHER_TABLE_CONFLICT_BLOCKED")
    def test_priority_buffer_and_date(self):
        zone=timezone(timedelta(hours=8))
        class E:
            class L:UTC8=zone
        for hour,minute,expected in ((19,19,True),(19,20,False),(20,0,False),(21,30,True)):
            with patch.object(R,"datetime") as clock:
                clock.now.return_value=datetime(2026,12,15,hour,minute,tzinfo=zone)
                self.assertEqual(R.time_ok(E,start_group=True),expected)
        with patch.object(R,"datetime") as clock:
            clock.now.return_value=datetime(2026,12,16,12,0,tzinfo=zone)
            self.assertFalse(R.time_ok(E,start_group=True))
    def test_import_does_not_preload_canonical_modules(self):
        import subprocess
        r=subprocess.run([sys.executable,"-B","-c","import sys; import screen_remaining_capital; assert 'qmt_extra_data' not in sys.modules; assert 'qmt_extra_financial_cache_import' not in sys.modules"],
            cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
