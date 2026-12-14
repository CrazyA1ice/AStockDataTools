"""Real temporary-file tests for resumable SHA-guarded swaps."""
import sys
import json
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_transaction_apply as A

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.folder=self.root/"stage"
        self.folder.mkdir()
        (self.folder/"backups").mkdir()
        self.targets={}
        self.entries={}
        for k in ("one","two"):
            target=self.root/(k+".parquet")
            backup=self.folder/"backups"/target.name
            staged=self.folder/target.name
            target.write_bytes(("old"+k).encode())
            backup.write_bytes(target.read_bytes())
            staged.write_bytes(("new"+k).encode())
            self.targets[k]=target
            self.entries[k]={"backup":str(backup),"old":A.sha(backup),"new":A.sha(staged)}

    def test_explicit_journal_binding(self):
        work=self.root
        folder=work/"exact-append-transaction-test"
        patch=work/"exact-five-period-patch-test"
        folder.mkdir();patch.mkdir()
        periods=A.T.PERIOD_COUNTS
        receipt={"format":"backtest_exact_five_period_patch_v1","append_only_ready":True,
                 "formal_market_files_written":False,"stockdays":1,
                 "months":[{"month":"2026-11","stockdays":1,
                            "keys":[["2026-11-25","BJ920000"]],
                            "append_only_ready":True,"existing_derived_conflicts":{},
                            "patches":{p:{"rows":n} for p,n in periods.items()},
                            "formal_sha256":{p:"old" for p in periods},"day_sha256":"day"}]}
        (patch/"receipt.json").write_text(json.dumps(receipt),encoding="utf-8")
        doc={"format":A.T.FORMAT,"month":"2026-11","status":"PREPARED_NOT_APPLIED",
             "formal_market_files_written":False,"stockdays":1,"day_sha256":"day",
             "patch_receipt_sha256":A.sha(patch/"receipt.json"),"run_dir":str(folder),
             "entries":{p:{"old":"old"} for p in periods},
             "counts":{p:{"added":n,"old_rows":100,"total_rows":100+n} for p,n in periods.items()}}
        journal=folder/"journal.json"
        journal.write_text(json.dumps(doc),encoding="utf-8")
        digest=A.sha(journal)
        result=A.binding(work,folder,patch,digest)
        self.assertEqual(result[-1],1)
        self.assertEqual(result[2],{("2026-11-25","BJ920000")})
        with self.assertRaisesRegex(ValueError,"OWNER_JOURNAL_SHA"):
            A.binding(work,folder,patch,"0"*64)
        doc["entries"]["1min"]["old"]="unrelated"
        journal.write_text(json.dumps(doc),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"PATCH_BASE_SHA"):
            A.binding(work,folder,patch,A.sha(journal))

    def test_swap_and_idempotent_resume(self):
        for _ in range(2):
            A.swap(self.targets,self.folder,self.entries,lambda:None,lambda x:None)
            self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"NEW"})

    def test_tampered_backup_stops_before_any_swap(self):
        Path(self.entries["two"]["backup"]).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"BACKUP_CHANGED"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

    def test_external_target_stops_before_any_swap(self):
        self.targets["two"].write_bytes(b"external")
        with self.assertRaisesRegex(ValueError,"EXTERNAL_TARGET_CHANGE"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

    def test_interrupted_after_first_swap_resumes(self):
        def guard():
            if A.sha(self.targets["one"])==self.entries["one"]["new"]:
                raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            A.swap(self.targets,self.folder,self.entries,guard,lambda x:None)
        self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"OLD"})
        A.swap(self.targets,self.folder,self.entries,lambda:None,lambda x:None)
        self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"NEW"})

    def test_tampered_staged_file_blocks(self):
        (self.folder/"two.parquet").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"STAGED_CHANGED"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

    def test_narrow_transaction_cannot_be_unpinned(self):
        P=A.P
        proof=dict(repair_kind=P.NARROW_KIND,month="2026-11",
            journal_sha256=P.NARROW_NOV_JOURNAL_SHA,patch_receipt_sha256=P.NARROW_NOV_PATCH_SHA,
            old_minute_sha256=P.NARROW_NOV_OLD_SHA,new_minute_sha256=P.NARROW_NOV_NEW_SHA,
            day_sha256=P.NARROW_NOV_DAY_SHA,transaction_folder=P.NARROW_NOV_TX,
            patch_folder=P.NARROW_NOV_PATCH,committed_keys=[["2026-11-25","BJ"+str(i)] for i in range(920001,920144)])
        self.assertTrue(P.narrow_nov_proof(proof))
        for key in ("journal_sha256","patch_receipt_sha256","new_minute_sha256","month","transaction_folder"):
            with self.subTest(key=key):
                self.assertFalse(P.narrow_nov_proof(dict(proof,**{key:"other"})))
        self.assertFalse(P.narrow_nov_proof(dict(proof,committed_keys=proof["committed_keys"][:-1])))

    def test_october_refresh_pin_pair(self):
        P=A.P
        proof=dict(repair_kind=P.NARROW_KIND,month="2026-10",
            journal_sha256=P.NARROW_OCT_REFRESH_JOURNAL_SHA,patch_receipt_sha256=P.NARROW_OCT_PATCH_SHA,
            old_minute_sha256=P.NARROW_OCT_OLD_SHA,new_minute_sha256=P.NARROW_OCT_NEW_SHA,
            day_sha256=P.NARROW_OCT_DAY_SHA,transaction_folder=P.NARROW_OCT_REFRESH_TX,
            patch_folder=P.NARROW_OCT_PATCH,committed_keys=[["2026-10-14","BJ"+str(i)] for i in range(920001,920136)])
        self.assertTrue(P.narrow_oct_proof(proof))
        self.assertTrue(P.narrow_oct_proof(dict(proof,journal_sha256=P.NARROW_OCT_JOURNAL_SHA,
                                             transaction_folder=P.NARROW_OCT_TX)))
        for key,value in (("journal_sha256",P.NARROW_OCT_JOURNAL_SHA),("transaction_folder",P.NARROW_OCT_TX),
                          ("patch_receipt_sha256","wrong"),("new_minute_sha256","wrong"),
                          ("committed_keys",proof["committed_keys"][:-1])):
            with self.subTest(key=key):
                self.assertFalse(P.narrow_oct_proof(dict(proof,**{key:value})))

    def test_october_refresh_parent_and_ledger_pins(self):
        P=A.P
        doc=dict(refresh_parent_journal_sha256=P.NARROW_OCT_JOURNAL_SHA,
                 entries={k:dict(old=old,new=new) for k,(old,new) in P.NARROW_OCT_REFRESH_LEDGERS.items()})
        A.verify_october_refresh_binding(doc,P.NARROW_OCT_REFRESH_JOURNAL_SHA)
        with self.assertRaisesRegex(ValueError,"REFRESH_PARENT_JOURNAL_PIN"):
            A.verify_october_refresh_binding(dict(doc,refresh_parent_journal_sha256="wrong"),P.NARROW_OCT_REFRESH_JOURNAL_SHA)
        for k in doc["entries"]:
            for field in ("old","new"):
                with self.subTest(ledger=k,field=field):
                    changed={**doc,"entries":{**doc["entries"],k:{**doc["entries"][k],field:"wrong"}}}
                    with self.assertRaisesRegex(ValueError,"REFRESH_SHARED_LEDGER_PIN"):
                        A.verify_october_refresh_binding(changed,P.NARROW_OCT_REFRESH_JOURNAL_SHA)

    def test_narrow_gate_allows_only_checkout_crlf_difference(self):
        prod=self.root/"production.py";loaded=self.root/"loaded.py"
        prod.write_bytes(b"# exact gate\r\nx=1\r\n")
        loaded.write_bytes(b"# exact gate\nx=1\n")
        pin=A.sha(prod)
        self.assertEqual(A.verify_narrow_gate(prod,loaded,pin),pin)
        loaded.write_bytes(b"# exact gate\nx=2\n")
        with self.assertRaisesRegex(ValueError,"PRODUCTION_GATE_CHANGED"):
            A.verify_narrow_gate(prod,loaded,pin)

    def test_narrow_gate_preserves_raw_production_pin(self):
        prod=self.root/"production.py";loaded=self.root/"loaded.py"
        prod.write_bytes(b"x=1\r\n");loaded.write_bytes(b"x=1\n")
        with self.assertRaisesRegex(ValueError,"PRODUCTION_GATE_CHANGED"):
            A.verify_narrow_gate(prod,loaded,A.sha(loaded))

if __name__=="__main__":
    unittest.main()
