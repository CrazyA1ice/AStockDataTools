import sys,tempfile,unittest
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import audit_etf_index_inventory as A

class InventoryTests(unittest.TestCase):
    def test_partial_and_missing_universe(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            for period in A.PERIODS:
                p=base/"etf"/period/"510300.SH"/"2026-12.parquet"
                p.parent.mkdir(parents=True);p.touch()
            p=base/"etf"/"day"/"159915.SZ"/"2026-11.parquet"
            p.parent.mkdir(parents=True);p.touch()
            r,s=A.inventory_kind(base,"etf",{"510300.SH","159915.SZ","510500.SH"},
                {"last_asset_fetch":{"etf":{"510300.SH":"2026-12-15"}}},date(2026,12,15))
            self.assertEqual(r["local_security_count"],2)
            self.assertEqual(r["local_eight_period_file_presence"],1)
            self.assertEqual(r["explicit_sector_missing_any_period"],2)
            self.assertEqual(r["explicit_sector_no_local_files"],1)
            self.assertEqual(r["periods"]["day"]["files"],2)
            self.assertEqual(len(s["day"]),2)
    def test_empty_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            r,_=A.inventory_kind(base,"index",set(),{},date(2026,12,15))
            self.assertEqual(r["local_security_count"],0)
            p=base/"index"/"day"/"000001.SH";p.mkdir(parents=True)
            (p/"2025.parquet").touch();(p/"2025-12.parquet").touch()
            r,_=A.inventory_kind(base,"index",set(),{},date(2026,12,15))
            self.assertEqual(r["anomalies"],{"ANNUAL_MONTHLY_OVERLAP":1})
    def test_real_footer_and_sector_subset(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);p=base/"bar.parquet"
            schema=pa.schema([("ts",pa.int64()),("symbol",pa.string()),
                *[(c,pa.float64()) for c in ("open","high","low","close","volume","amount")]])
            pq.write_table(pa.Table.from_pylist([dict(ts=1797292800000,symbol="SH510300",
                **{c:1.0 for c in ("open","high","low","close","volume","amount")})],schema=schema),p)
            r=A.footer(p);self.assertEqual(r["status"],"FOOTER_TIMESTAMP_RANGE")
            self.assertEqual(r["rows"],1)
            s=base/"sectors"/"snapshots"/"2026-12-15-0123456789abcdef.parquet";s.parent.mkdir(parents=True)
            pq.write_table(pa.table({"asof":["2026-12-15"]*3,"sector":["ETF","沪深基金","沪深指数"],
                "symbol":["510300.SH","160000.SZ","000001.SH"]}),s)
            members,meta=A.sector_members(base,date(2026,12,15))
            self.assertEqual(members,{"etf":{"510300.SH"},"index":{"000001.SH"}})
            self.assertFalse(meta["expected_universe_complete"])
            s.with_name("2026-12-15-fedcba9876543210.parquet").write_bytes(s.read_bytes())
            members,meta=A.sector_members(base,date(2026,12,15))
            self.assertEqual(meta["status"],"AMBIGUOUS_LATEST_SECTOR_SNAPSHOT")
            self.assertFalse(members["etf"])
if __name__=="__main__":unittest.main()
