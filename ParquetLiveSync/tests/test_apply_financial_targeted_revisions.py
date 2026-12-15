import sys,unittest,tempfile,subprocess
from pathlib import Path
from collections import Counter
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import financial_targeted_revision_guard as G
import preview_financial_targeted_revisions as T
import qmt_extra_financial_cache_import as I
import capital_extension_batch_guard as B
import capital_mixed_table_guard as M
import capital_remaining_manifest_guard as R

class RevisionApplyTests(unittest.TestCase):
    def test_exact_holder_replay_and_future_strict_addition(self):
        a=dict(name="A",type="old",quantity=10,declareDate=20261201,endDate=20260930)
        b=dict(a,type="new")
        old=I._rows([a]);cur=I._rows([b]);saved=old|cur
        p=T.holder_type_pairs(old,cur)
        self.assertTrue(G.holder_replay(p,old,cur,saved,cur,G.ASOF)["finite_revision_verified"])
        more=cur|I._rows([dict(b,name="B")])
        self.assertTrue(G.holder_replay(p,old,cur,saved,more,"2026-12-16")["finite_revision_verified"])
        for invalid,asof in ((more,G.ASOF),(old,"2026-12-16"),(cur|I._rows([dict(b,type="another")]),"2026-12-16"),(old|cur,"2026-12-16")):
            with self.assertRaises(ValueError):G.holder_replay(p,old,cur,saved,invalid,asof)
    def test_type_policy_cannot_hide_business_change(self):
        a=dict(name="A",type="old",quantity=10);b=dict(a,type="new")
        old=I._rows([a]);cur=I._rows([b]);p=T.holder_type_pairs(old,cur)
        invalid=I._rows([dict(b,quantity=20)])
        with self.assertRaises(ValueError):G.holder_replay(p,old,invalid,old|invalid,invalid,G.ASOF)
    def test_default_strict_and_scoped_holder_route(self):
        code="300225.SZ";source={t:[] for t in I.E.FIN_TABLES}
        a=dict(_index="0",name="A",type="old");b=dict(a,type="new")
        source["Top10Holder"]=[b];old=I._rows([a]);cur=I._rows([b])
        def prior(extra,code,table):
            return (G.ASOF,old|cur) if table=="Top10Holder" else (None,None)
        def validate(extra,workspace,code,table,asof,saved,fresh,raw_counter):
            if table=="Top10Holder":return dict(finite_revision_verified=True,revision_kind="holder_type")
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(B,"validate_if_active",return_value=None),patch.object(M,"validate_if_active",return_value=None),patch.object(R,"validate_if_active",return_value=None),patch.object(G,"validate_if_active",side_effect=validate):
            with self.assertRaisesRegex(ValueError,"table=Top10Holder"):
                I._plan_symbol(Path("."),code,G.ASOF,source,capital_extension_workspace=Path("."))
            report,staged=I._plan_symbol(Path("."),code,G.ASOF,source,capital_approved_symbol=code,capital_extension_workspace=Path("."))
            self.assertFalse(staged);self.assertTrue(report["Top10Holder"]["scoped_observation_revision"]["finite_revision_verified"])
            self.assertNotIn("scoped_m_quarter_semantic_exception",report["Top10Holder"])
    def test_absent_and_corrupt_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);code="300225.SZ"
            self.assertIsNone(G.validate_if_active(p,p,code,"Top10Holder",G.ASOF,Counter(),[],I._rows))
            m=G.activation_path(p,code);m.parent.mkdir(parents=True);m.write_text("{}")
            with self.assertRaisesRegex(ValueError,"SOURCE_HISTORY_CONFLICT"):
                G.validate_if_active(p,p,code,"Top10Holder",G.ASOF,Counter(),[],I._rows)
    def test_window_status_distinguishes_deferral_from_failure(self):
        from datetime import datetime,timezone,timedelta
        from apply_financial_targeted_revisions import window_status
        zone=timezone(timedelta(hours=8))
        def at(day,h,m):return datetime(2026,12,day,h,m,tzinfo=zone)
        self.assertEqual(window_status(at(15,19,9),True),"READY")
        self.assertEqual(window_status(at(15,19,10),True),"APPLY_START_BUFFER")
        self.assertEqual(window_status(at(15,19,10)),"READY")
        self.assertEqual(window_status(at(15,20,5)),"DAILY_UPDATE_PRIORITY_WINDOW")
        self.assertEqual(window_status(at(15,21,30),True),"READY")
        self.assertEqual(window_status(at(15,23,45),True),"APPLY_START_BUFFER")
        self.assertEqual(window_status(at(16,10,0),True),"OBSERVATION_DATE_CHANGED")
        self.assertEqual(window_status(at(16,10,0)),"READY")
    def test_writer_contention_only_defers_on_acquisition(self):
        from contextlib import contextmanager,ExitStack
        from apply_financial_targeted_revisions import acquire_writer
        import errno
        @contextmanager
        def busy():
            try:raise PermissionError(errno.EACCES,"locked")
            except OSError as exc:
                raise ValueError("Another Parquet GUI/CLI update is already running") from exc
            yield
        @contextmanager
        def invalid():
            raise ValueError("Linked Parquet updater workspace/lock refused")
            yield
        released=[]
        @contextmanager
        def free():
            try:yield
            finally:released.append(True)
        with ExitStack() as stack:
            self.assertFalse(acquire_writer(stack,busy))
            with self.assertRaisesRegex(ValueError,"Linked"):
                acquire_writer(stack,invalid)
        with self.assertRaisesRegex(ValueError,"transaction body"):
            with ExitStack() as stack:
                self.assertTrue(acquire_writer(stack,free))
                raise ValueError("transaction body")
        self.assertEqual(released,[True])
    def test_rebase_only_identical_pending_entries(self):
        from apply_financial_targeted_revisions import rebase_selection,rebase_postimage,rebase_inventory_status
        import json
        codes=[f"{i:06d}.SZ" for i in range(48)]
        entry=dict(reason="SOURCE_HISTORY_CONFLICT",asof="2026-12-15",detail="table=Capital",attempts=1)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            frozen=dict(format="qmt_financial_cache_import_v1",root=str(root),daily_cursor="old",
                pending={c:dict(entry) for c in codes})
            live=json.loads(json.dumps(frozen));live["daily_cursor"]="new"
            live["pending"][codes[0]]["attempts"]=2
            del live["pending"][codes[1]]
            live["pending"]["999999.SZ"]=dict(entry)
            eligible,skipped=rebase_selection(frozen,live,codes)
            self.assertEqual(len(eligible),46)
            self.assertEqual(skipped,{codes[0]:"PENDING_ENTRY_CHANGED",codes[1]:"NO_LONGER_PENDING"})
            self.assertEqual(rebase_inventory_status({"x":"a"},{"x":"b"}),"HISTORY_CHANGED_REBASE_REQUIRED")
            eligible.remove(codes[2])
            post=json.loads(rebase_postimage(json.dumps(live).encode(),root,frozen,eligible))
            self.assertEqual(post["daily_cursor"],"new")
            self.assertEqual(set(post["pending"]),{codes[0],codes[2],"999999.SZ"})
            self.assertEqual(post["pending"][codes[0]]["attempts"],2)
            with self.assertRaises(ValueError):
                rebase_postimage(json.dumps(live).encode(),root,frozen,{codes[0]})
    def test_rebase_date_window_preserves_priority(self):
        from datetime import datetime,timezone,timedelta
        from apply_financial_targeted_revisions import window_status
        zone=timezone(timedelta(hours=8))
        self.assertEqual(window_status(datetime(2026,12,16,10,0,tzinfo=zone),True,True),"READY")
        self.assertEqual(window_status(datetime(2026,12,16,20,5,tzinfo=zone),True,True),"DAILY_UPDATE_PRIORITY_WINDOW")
        self.assertEqual(window_status(datetime(2026,12,16,19,10,tzinfo=zone),True,True),"APPLY_START_BUFFER")
        self.assertEqual(window_status(datetime(2026,12,14,10,0,tzinfo=zone),True,True),"OBSERVATION_DATE_CHANGED")
    def test_driver_import_isolated(self):
        r=subprocess.run([sys.executable,"-B","-c","import sys;import apply_financial_targeted_revisions;assert 'qmt_extra_data' not in sys.modules;assert 'qmt_extra_financial_cache_import' not in sys.modules"],cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
