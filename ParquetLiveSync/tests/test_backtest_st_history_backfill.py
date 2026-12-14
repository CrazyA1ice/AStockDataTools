from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_st_history_backfill as A

class FakeCursor:
    fields=list(A.FIELDS)
    error_code="0"
    error_msg=""
    def __init__(self,rows):
        self.rows=iter(rows)
    def next(self):
        self.current=next(self.rows,None)
        return self.current is not None
    def get_row_data(self):
        return self.current

class FakeBS:
    def __init__(self,rows):self.rows=rows;self.calls=[]
    def query_history_k_data_plus(self,code,fields,**kwargs):
        self.calls.append((code,fields,kwargs))
        return FakeCursor(self.rows)

class STBackfillTests(unittest.TestCase):
    def setUp(self):
        self.end=date(2026,12,9)
        self.rows=[["2011-01-04","sh.600898","10","3","1","0"],
                   ["2025-05-06","sh.600898","5","3","0","1"],
                   ["2025-05-07","sh.600898","","3","",""]]
    def test_narrow_full_range_query(self):
        bs=FakeBS(self.rows)
        self.assertEqual(A.collect(bs,"SH600898",self.end),self.rows)
        self.assertEqual(len(bs.calls),1)
        self.assertEqual(bs.calls[0][1],"date,code,preclose,adjustflag,tradestatus,isST")
        self.assertEqual(bs.calls[0][2]["start_date"],"2011-01-01")
        self.assertEqual(bs.calls[0][2]["end_date"],"2026-12-09")
    def test_unknown_not_inferred_and_controls(self):
        raw=A.parse(self.rows,"SH600898",self.end)
        checks=A.compare(raw,{date(2011,1,4):False,date(2025,5,6):False,
                               date(2025,5,7):True,date(2025,5,8):False})
        self.assertEqual(checks,{"CONTROL_ST_MATCH":1,"CONTROL_ST_CONFLICT":1,
                                 "CONTROL_ST_UNKNOWN":1,"CONTROL_DATE_ABSENT":1})
    def test_wrong_symbol_duplicate_and_future_rejected(self):
        for rows in (self.rows+self.rows[:1],
                     [["2025-01-02","sh.600999","10","3","1","0"]],
                     [["2026-12-10","sh.600898","10","3","1","0"]]):
            with self.assertRaisesRegex(ValueError,"ST_BACKFILL_ROW_SCOPE"):
                A.parse(rows,"SH600898",self.end)
    def test_resume_without_repeating_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"SH600898.json").write_text("{}",encoding="utf-8")
            self.assertEqual(A.choose({"SH600898","SH600519","SH600001"},p,1),["SH600519"])
            self.assertEqual(A.choose({"SH600898","SH600519","SH600001"},p,2),["SH600519","SH600001"])

if __name__=="__main__":unittest.main()
