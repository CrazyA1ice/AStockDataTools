"""Exercise exact October exceptions and recoverable November swaps offline."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pyarrow as pa
import pyarrow.parquet as pq
import migrate_paid241_nov as M
import build_paid241_oct_private_candidate as O

class MonthMigrationTests(unittest.TestCase):
    def test_01_oct_exact_allowed_exceptions_only(self):
        old={("2026-10-14","SH600000"),("2026-10-08","SH600000")}|O.ALLOWED
        bridge={("2026-10-14","SH600000")}
        overlay=old-O.ALLOWED
        first,second,missing=O.plan(old,bridge,overlay)
        self.assertEqual(first,bridge)
        self.assertEqual(second,overlay-bridge)
        self.assertEqual(missing,O.ALLOWED)
        self.assertFalse(first&second)
        self.assertEqual(first|second|missing,old)
        with self.assertRaisesRegex(ValueError,"UNEXPECTED_GAP"):
            O.plan(old|{("2026-10-08","SH600001")},bridge,overlay)

    def test_02_legacy_group_has_no_fabricated_opening(self):
        day="2026-10-08";sym="SZ301139"
        rows=[{"ts":int(datetime(2026,10,8,h,m,tzinfo=O.Q.CN).timestamp()*1000),
               "symbol":sym,"open":10.,"high":10.,"low":10.,"close":10.,
               "volume":1.,"amount":10.} for h,m in sorted(O.Q.GRID-{(9,30)})]
        t=O.validate_group(rows,(day,sym),old=True)
        self.assertEqual(t.num_rows,240)
        with self.assertRaises(ValueError):
            O.validate_group(rows,(day,sym),old=False)

    def test_03_derived_rebuild_conserves_and_keeps_unrelated(self):
        with TemporaryDirectory() as t:
            folder=Path(t);candidate=folder/"source.parquet"
            sym="SH600000";day="2026-11-02"
            rows=[{"ts":int(datetime(2026,11,2,h,m,tzinfo=O.Q.CN).timestamp()*1000),
                   "symbol":sym,"open":10.,"high":10.,"low":10.,"close":10.,
                   "volume":100.,"amount":1000.} for h,m in sorted(O.Q.GRID)]
            pq.write_table(pa.Table.from_pylist(rows,schema=M.S.SCHEMA),candidate)
            targets={p:folder/("old-"+p+".parquet") for p in M.D.PERIODS}
            rules={p:{"timestamp_shift_from_1min_last_ms":0,"volume_factor":1.,
                      "amount_factor":1.} for p in M.D.PERIODS}
            for p,path in targets.items():
                bars=M.D.aggregate_stock_day(rows,p,one_minute_offset_ms=0)
                extra={**bars[0],"symbol":"SZ000001"}
                pq.write_table(pa.Table.from_pylist([bars[0],extra],schema=M.S.SCHEMA),path)
            with patch.object(M,"N",1):
                out,counts,kept=M.make_cycles(candidate,folder,rules,{(day,sym)},targets,lambda _:None)
            self.assertEqual(counts,{"5min":48,"15min":16,"30min":8,"60min":4})
            self.assertEqual(kept,{p:1 for p in M.D.PERIODS})
            for p,path in out.items():
                new=pq.read_table(path).to_pylist()
                own=[r for r in new if r["symbol"]==sym]
                self.assertEqual(sum(r["volume"] for r in own),24100.)
                self.assertEqual(sum(r["amount"] for r in own),241000.)
                self.assertEqual(len(new),counts[p]+1)

    def test_04_recoverable_swaps_and_backup_protection(self):
        with TemporaryDirectory() as t:
            base=Path(t);workspace=base/"market_update";workspace.mkdir()
            folder=base/"stage";folder.mkdir()
            for p in M.PERIODS+("day",): (base/p).mkdir()
            day=base/"day"/(M.MONTH+".parquet");day.write_bytes(b"day")
            targets=M.paths(base,workspace,folder) if False else {
                **{p:base/p/(M.MONTH+".parquet") for p in M.PERIODS},
                "minute_ledger":workspace/"commits.json",
                "derived_ledger":workspace/"four_cycle_commits.json",
                "rules":workspace/"four_cycle_paid_rules.json"}
            backups=workspace/"backups"/"paid241-nov-migration";backups.mkdir(parents=True)
            entries={}
            for key,target in targets.items():
                target.write_bytes(("old"+key).encode())
                staged=folder/(key+target.suffix);staged.write_bytes(("new"+key).encode())
                backup=backups/(key+target.suffix);backup.write_bytes(target.read_bytes())
                entries[key]={"old":M.sha(target),"new":M.sha(staged),"backup":str(backup)}
            journal={"format":M.FORMAT,"month":M.MONTH,"root":str(base.resolve()),"entries":entries,
                     "stockdays":M.N,"day_exception_sha256":M.EXCEPTION_SHA,
                     "derived_counts":{},"unrelated_rows_preserved":{}}
            M.S._save(folder/"journal.json",journal)
            with patch.object(M.L,"storage_root",return_value=base), \
                 patch.object(M.P,"OLD",entries["1min"]["old"]), \
                 patch.object(M,"OLD_LEDGER_SHA",entries["minute_ledger"]["old"]), \
                 patch.object(M,"DAY_SHA",M.sha(day)):
                # A damaged backup must stop before any target changes.
                backup=Path(entries["5min"]["backup"]);saved=backup.read_bytes()
                backup.write_bytes(b"wrong")
                with self.assertRaisesRegex(ValueError,"BACKUP_CHANGED"):
                    M.commit(base,workspace,folder,targets,journal,lambda _:None)
                self.assertTrue(all(M.sha(targets[k])==e["old"] for k,e in entries.items()))
                backup.write_bytes(saved)
                # Simulate a process interruption after one successfully swapped file.
                targets["1min"].write_bytes((folder/"1min.parquet").read_bytes())
                result=M.commit(base,workspace,folder,targets,journal,lambda _:None)
                self.assertEqual(result["status"],"NOV_FIVE_PERIODS_COMMITTED")
                self.assertTrue(all(M.sha(targets[k])==e["new"] for k,e in entries.items()))
                M.commit(base,workspace,folder,targets,journal,lambda _:None)
                self.assertTrue((folder/"complete.json").is_file())

if __name__=="__main__":
    unittest.main()
