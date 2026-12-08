from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exchange_delist_evidence as X

class ExchangeDelistTests(unittest.TestCase):
    def test_sz_termination_tab_and_code_normalization(self):
        rows=[{"证券代码":"622","证券简称":"sample","上市日期":"1996-01-01",
               "终止上市日期":"2025-07-16 00:00:00"},
              {"证券代码":"200622","证券简称":"B","上市日期":"1996-01-01",
               "终止上市日期":"2025-07-16"},
              {"证券代码":"000584","上市日期":"1996-01-01","暂停上市日期":"2025-07-11"}]
        self.assertEqual(set(X.parse_list("SZ",rows)),{"SZ000622"})
        self.assertEqual(X.parse_list("SZ",rows)["SZ000622"][0]["out"],"2025-07-16")

    def test_sse_prefers_a_security_code(self):
        rows=[{"A_STOCK_CODE":"600898","COMPANY_CODE":"900000","LIST_DATE":"1996-01-01",
               "DELIST_DATE":"2025-02-10"},{"COMPANY_CODE":"900001","LIST_DATE":"1996-01-01",
               "DELIST_DATE":"2025-02-10"}]
        self.assertEqual(set(X.parse_list("SH",rows)),{"SH600898"})

    def test_date_controls_fail_closed(self):
        known={s:[{"out":d["delisted_from"]}] for s,d in X.E.EVIDENCE.items()
               if s.startswith("SH") and d.get("delisted_from")}
        self.assertTrue(X.controls("SH",known)[0])
        known["SH600898"]=[{"out":"2025-01-24"}]
        self.assertFalse(X.controls("SH",known)[0])
        self.assertFalse(X.controls("SZ",{})[0])

    def test_strict_postdate_and_dual_identity(self):
        s="SZ000622";m={s:[{"type":"1","status":"0","ipoDate":"1996-01-01","outDate":"2025-07-16"}]}
        listed={"SZ":{s:[{"ipo":"1996-01-01","out":"2025-07-16","name":"sample"}]}}
        records=[{"symbol":s,"day":d,"year":2025,"metadata_review":"POSTDELIST_METADATA_HINT"}
                 for d in ("2025-07-16","2025-07-17")]
        meta={"records":records,"counts":{"POSTDELIST_METADATA_HINT":2}}
        self.assertEqual(X.review(meta,m,listed,{"SZ":True})["counts"],
                         {"EXCHANGE_DATE_BOUNDARY_UNRESOLVED":1,X.MATCH:1})
        self.assertEqual(X.review(meta,m,listed,{"SZ":False})["counts"],{"EXCHANGE_SOURCE_UNVERIFIED":2})
        listed["SZ"][s][0]["ipo"]="1997-01-01"
        self.assertEqual(X.review(meta,m,listed,{"SZ":True})["counts"],{"EXCHANGE_BAOSTOCK_DATE_DISAGREEMENT":2})

    def test_sse_never_certified_by_ambiguous_field(self):
        s="SH600898";m={s:[{"type":"1","status":"0","ipoDate":"1996-01-01","outDate":"2025-02-10"}]}
        listed={"SH":{s:[{"ipo":"1996-01-01","out":"2025-02-10","name":"sample"}]}}
        meta={"records":[{"symbol":s,"day":"2025-02-11","year":2025,"metadata_review":"POSTDELIST_METADATA_HINT"}],
              "counts":{"POSTDELIST_METADATA_HINT":1}}
        self.assertEqual(X.review(meta,m,listed,{"SH":True})["counts"],{X.SH_MATCH:1})
        listed["SH"][s].append(dict(listed["SH"][s][0]))
        self.assertEqual(X.review(meta,m,listed,{"SH":True})["counts"],{"EXCHANGE_IDENTITY_AMBIGUOUS":1})

if __name__=="__main__":unittest.main()
