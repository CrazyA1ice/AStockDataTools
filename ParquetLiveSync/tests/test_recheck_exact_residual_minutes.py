import sys
import unittest
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import recheck_exact_residual_minutes as R

DAY=date(2026,10,14)
CN=timezone(timedelta(hours=8))
GRID={(9,m) for m in range(30,60)}|{(10,m) for m in range(60)}|{(11,m) for m in range(31)}|{(13,m) for m in range(1,60)}|{(14,m) for m in range(60)}|{(15,0)}
STAMPS=[datetime(2026,10,14,h,m,tzinfo=CN) for h,m in sorted(GRID)]

class ResidualTests(unittest.TestCase):
    def test_exact_and_missing_auction(self):
        self.assertEqual(R.grid_diagnostic(STAMPS,DAY,GRID,241)["grid"],"EXACT_241")
        result=R.grid_diagnostic(STAMPS[1:],DAY,GRID,240)
        self.assertEqual(result["grid"],"ONLY_0930_MISSING")
        self.assertEqual(result["missing_slots"],["09:30"])

    def test_partial_and_empty(self):
        self.assertEqual(R.grid_diagnostic(STAMPS[2:],DAY,GRID,239)["grid"],"INCOMPLETE_GRID")
        self.assertEqual(R.grid_diagnostic([],DAY,GRID,0)["grid"],"EMPTY_CACHE")

    def test_duplicate_offgrid_wrong_day_and_parse_failure(self):
        for stamps,n in ((STAMPS[:-1]+[STAMPS[0]],241),
                         (STAMPS[:-1]+[STAMPS[-1]+timedelta(minutes=1)],241),
                         (STAMPS[:-1]+[STAMPS[-1]+timedelta(days=1)],241),
                         (STAMPS[:-1]+[STAMPS[-1]+timedelta(seconds=1)],241),
                         (STAMPS[:-1],241)):
            self.assertEqual(R.grid_diagnostic(stamps,DAY,GRID,n)["grid"],"INVALID_OR_OFFGRID")

    def test_select_only_exact_144_scope(self):
        classes={}
        for month,counts in R.EXPECTED.items():
            i=0
            for name,n in counts.items():
                for _ in range(n):
                    i+=1;classes[(month+"-14",f"BJ{i:06d}")]=name
        keys=R.select_keys(classes,"2026-10")
        self.assertEqual(len(keys),96)
        self.assertEqual(len(R.select_keys(classes,"2026-11")),48)
        self.assertEqual(len(R.select_keys(classes,"2026-10",keys[:1])),95)
        self.assertTrue(all(classes[k] in R.TARGETS for k in keys))
        classes[keys[0]]="OTHER"
        with self.assertRaisesRegex(ValueError,"CLASS_SCOPE"):
            R.select_keys(classes,"2026-10")

    def replay_fixture(self,mode):
        rows=[{"key":(str(DAY),"BJ920001")}]*241
        table=SimpleNamespace(num_rows=241,to_pylist=lambda:rows)
        def normal(*args,**kw):
            if mode=="strict":return table
            if not kw["allow_zero_turnover_quote_only"]:
                raise ValueError(R.EXTREMA if mode!="other" else "other")
            kw["day_advisory"].append(dict(symbol="BJ920001",reason=R.EXTREMA,
                classification=R.QUOTE if mode!="wrong_advisory" else "OTHER"))
            return table
        U=SimpleNamespace(normal_qmt_day=normal)
        E=SimpleNamespace(exception_detail=lambda *a:dict(classification=R.QUOTE,
            traded_field_differences=["high"] if mode=="traded_conflict" else []))
        M=SimpleNamespace(grid_type=lambda r:"NATIVE_241",key=lambda r:r["key"])
        return R.replay(U,E,M,[],"920001.BJ",DAY,{},None,{})

    def test_strict_and_quote_candidates_distinct(self):
        self.assertEqual(self.replay_fixture("strict")[0],"STRICT_241_PRIVATE_CANDIDATE")
        self.assertEqual(self.replay_fixture("quote")[0],"QUOTE_ONLY_EXTREMA_PRIVATE_REVIEW")

    def test_other_errors_and_traded_conflicts_not_accepted(self):
        for mode in ("other","wrong_advisory","traded_conflict"):
            with self.subTest(mode=mode),self.assertRaises(ValueError):
                self.replay_fixture(mode)

if __name__=="__main__":unittest.main()
