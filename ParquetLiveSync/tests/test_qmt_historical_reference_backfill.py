from datetime import date,datetime
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_historical_reference_backfill as A

class Frame:
    columns=["time","preClose","suspendFlag"]
    def __init__(self,rows):self.rows=rows
    def to_dict(self,orient):return self.rows

class ReferenceTests(unittest.TestCase):
    def stamp(self,d):
        return int(datetime(d.year,d.month,d.day,15,tzinfo=A.L.UTC8).timestamp()*1000)
    def test_raw_qmt_reference_and_unknown(self):
        d1,d2=date(2025,1,2),date(2025,1,3)
        rows,result=A.normalize("SH600001",Frame([
            {"time":self.stamp(d1),"preClose":13.889999999999999,"suspendFlag":-1},
            {"time":self.stamp(d2),"preClose":0,"suspendFlag":None}]))
        self.assertEqual(rows,[{"symbol":"SH600001","d":d1,"preclose":13.889999999999999,"suspend_flag":-1},
                              {"symbol":"SH600001","d":d2,"preclose":None,"suspend_flag":None}])
        self.assertEqual(result["counts"],{"PRECLOSE_VALID":1,"SUSPEND_FLAG_-1":1,
                                           "PRECLOSE_UNKNOWN":1,"SUSPEND_FLAG_UNKNOWN":1})
    def test_absence_is_not_suspension(self):
        for frame in (None,Frame([])):
            rows,result=A.normalize("SH600001",frame)
            self.assertEqual(rows,[])
            self.assertEqual(result["rows"],0)
    def test_duplicate_and_future_rejected(self):
        item={"time":self.stamp(date(2025,1,2)),"preClose":10.,"suspendFlag":0}
        with self.assertRaisesRegex(ValueError,"REFERENCE_DUPLICATE"):
            A.normalize("SH600001",Frame([item,item]))
        with self.assertRaisesRegex(ValueError,"REFERENCE_DUPLICATE"):
            A.normalize("SH600001",Frame([{**item,"time":self.stamp(date(2026,12,10))}]))
    def test_narrow_native_call_and_exact_scope(self):
        class Xt:
            def get_market_data_ex(self,**kwargs):
                self.kwargs=kwargs
                return {"600001.SH":Frame([])}
        xt=Xt()
        rows,result=A.read_batch(xt,["SH600001","SZ000001"])
        self.assertEqual(rows,[])
        self.assertEqual(set(result),{"SH600001","SZ000001"})
        self.assertEqual(xt.kwargs["field_list"],["time","preClose","suspendFlag"])
        self.assertEqual(xt.kwargs["dividend_type"],"none")
        self.assertFalse(xt.kwargs["fill_data"])
        self.assertNotIn("subscribe",xt.kwargs)
        self.assertEqual(A.SCHEMA.names,["symbol","d","preclose","suspend_flag"])
    def test_fixed_partition(self):
        groups=A.batches([str(x) for x in range(5209)])
        self.assertEqual(len(groups),261)
        self.assertEqual(len(groups[-1]),9)

if __name__=="__main__":unittest.main()
