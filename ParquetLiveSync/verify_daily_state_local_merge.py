#!/usr/bin/env python3
"""Run tests against explicit prepared/production modules without shell -c quoting."""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import unittest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--tests",type=Path,required=True)
    p.add_argument("--check-old",action="store_true")
    a=p.parse_args()
    stage=a.stage.resolve();module=a.module.resolve()
    sys.path[:0]=[str(stage),str(module)]
    import qmt_daily_trade_state_snapshot as snapshot
    import market_daily_verification as verifier
    for mod in (snapshot,verifier):
        if Path(mod.__file__).resolve().parent!=stage:
            raise RuntimeError("WRONG_TEST_MODULE:"+str(mod.__file__))
    loader=unittest.TestLoader()
    patterns=("test_qmt_daily_trade_state_snapshot.py","test_qmt_daily_trade_state_schedule.py",
              "test_market_daily_verification.py")
    suite=unittest.TestSuite(loader.discover(str(a.tests),pattern=pattern) for pattern in patterns)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    print("DAILY_STATE_EXPLICIT_MODULE_TESTS="+json.dumps({"tests":result.testsRun,
          "stage":str(stage),"failures":len(result.failures),"errors":len(result.errors)},sort_keys=True),flush=True)
    if a.check_old:
        if stage==module:raise RuntimeError("OLD_CHECK_REQUIRES_PREPARED_DIRECTORY")
        spec=importlib.util.spec_from_file_location("original_verifier",module/"market_daily_verification.py")
        old=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(old)
        run=json.loads((module/"work"/"last-afternoon-unified.json").read_text(encoding="utf-8-sig"))
        cfg=module/"work"/"market_update"/"sources.local.json"
        sources=old._source_expected(cfg if cfg.exists() else module/"market_sources.json")
        if old.report(run,expected_sources=sources)!=verifier.report(run,expected_sources=sources):
            raise RuntimeError("OLD_REPORT_BEHAVIOR_CHANGED")
        print("OLD_REPORT_BEHAVIOR_PRESERVED=TRUE",flush=True)
    return 0

if __name__=="__main__":
    sys.exit(main())
