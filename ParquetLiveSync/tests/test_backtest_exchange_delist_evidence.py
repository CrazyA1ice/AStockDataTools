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

    def test_compact_sse_dates_and_rejection(self):
        row={"COMPANY_CODE":"600898","LIST_DATE":"19960101","DELIST_DATE":"20250210"}
        self.assertEqual(X.parse_list("SH",[row])["SH600898"][0]["out"],"2025-02-10")
        self.assertEqual(str(X.parse_date("2025-02-10T00:00:00.000")),"2025-02-10")
        self.assertIsNone(X.parse_date("20250230"))
        self.assertIsNone(X.parse_date("2025-02-10T15:00:00"))
        self.assertEqual(X.sse_schema([row])["parse_reasons"],{"PARSED":1})
        self.assertEqual(X.sse_schema([row])["known_control_rows"],[row])

    def test_sse_diagnostic_does_not_promote_invalid_dates(self):
        row={"COMPANY_CODE":"600898","LIST_DATE":"19960101","DELIST_DATE":"--"}
        self.assertEqual(X.parse_list("SH",[row]),{})
        self.assertEqual(X.sse_schema([row])["parse_reasons"],{"DELIST_DATE_UNPARSED":1})

    def test_documented_jinzhou_discrepancy_is_exact_and_not_general_tolerance(self):
        known={s:[{"out":d["delisted_from"]}] for s,d in X.E.EVIDENCE.items()
               if s.startswith("SH") and d.get("delisted_from")}
        known["SH600190"]=[{"out":"2025-07-28"},{"out":"2025-07-28"}]
        ok,details=X.controls("SH",known)
        self.assertTrue(ok)
        self.assertEqual(details["SH600190"]["control_class"],"DOCUMENTED_NONTERMINATION_FIELD_DATE")
        self.assertEqual(details["SH600190"]["expected"],"2025-07-25")
        self.assertEqual(details["SH600190"]["actual"],["2025-07-28"])
        known["SH600898"]=[{"out":"2025-02-11"}]
        self.assertFalse(X.controls("SH",known)[0])
        known["SH600898"]=[{"out":"2025-02-10"}]
        known["SH600190"]=[{"out":"2025-07-29"}]
        self.assertFalse(X.controls("SH",known)[0])

    def test_documented_control_never_promoted_as_sse_corroboration(self):
        s="SH600190"
        m={s:[{"type":"1","status":"0","ipoDate":"1999-06-09","outDate":"2025-07-28"}]}
        listed={"SH":{s:[{"ipo":"1999-06-09","out":"2025-07-28","name":"sample"}]}}
        meta={"records":[{"symbol":s,"day":"2025-07-29","year":2025,
                          "metadata_review":"POSTDELIST_METADATA_HINT"}],
              "counts":{"POSTDELIST_METADATA_HINT":1}}
        self.assertEqual(X.review(meta,m,listed,{"SH":True})["counts"],
                         {"SSE_DOCUMENTED_DATE_SEMANTICS_CONFLICT":1})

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

    def test_stdlib_http_size_and_identity(self):
        from unittest.mock import patch, MagicMock
        response=MagicMock()
        response.__enter__.return_value=response
        response.status=200
        response.geturl.return_value=X.SSE_URL
        response.read.return_value=b'{}'
        with patch("urllib.request.urlopen",return_value=response) as call:
            self.assertEqual(X.fetch("SH"),b'{}')
            self.assertEqual(call.call_args.kwargs["timeout"],25)
            self.assertIn("COMPANY_STATUS=3",call.call_args.args[0].full_url)
            response.geturl.return_value="https://example.com/"
            with self.assertRaisesRegex(ValueError,"EXCHANGE_HTTP_IDENTITY"):
                X.fetch("SH")
            response.geturl.return_value=X.SSE_URL
            response.read.return_value=b'x'*(10*1024*1024+1)
            with self.assertRaisesRegex(ValueError,"EXCHANGE_RESPONSE_SIZE"):
                X.fetch("SH")

    def test_stdlib_xlsx_strings_serial_dates_and_formula_guard(self):
        from io import BytesIO
        from zipfile import ZipFile
        from datetime import date
        ns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        rel="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        package="http://schemas.openxmlformats.org/package/2006/relationships"
        names=("证券代码","证券简称","上市日期","终止上市日期","样本")
        workbook=f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="data" sheetId="1" r:id="rId1"/></sheets></workbook>'
        relationships=f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        shared=f'<sst xmlns="{ns}">'+''.join(f'<si><t>{v}</t></si>' for v in names)+'</sst>'
        header=''.join(f'<c r="{col}1" t="s"><v>{i}</v></c>' for i,col in enumerate("ABCD"))
        serial=(date(2025,7,16)-date(1899,12,30)).days
        body=f'<c r="A2"><v>622</v></c><c r="B2" t="s"><v>4</v></c><c r="C2" t="inlineStr"><is><t>1996-01-01</t></is></c><c r="D2"><v>{serial}</v></c>'
        def make(row):
            buf=BytesIO()
            with ZipFile(buf,"w") as z:
                z.writestr("xl/workbook.xml",workbook)
                z.writestr("xl/_rels/workbook.xml.rels",relationships)
                z.writestr("xl/sharedStrings.xml",shared)
                z.writestr("xl/worksheets/sheet1.xml",f'<worksheet xmlns="{ns}"><sheetData><row r="1">{header}</row><row r="2">{row}</row></sheetData></worksheet>')
            return buf.getvalue()
        rows=X.decode("SZ",make(body))
        self.assertEqual(X.parse_list("SZ",rows)["SZ000622"][0]["out"],"2025-07-16")
        with self.assertRaisesRegex(ValueError,"SZSE_XLSX_FORMULA"):
            X.decode("SZ",make(body.replace("<v>622</v>","<f>1+1</f><v>622</v>")))

    def test_sse_never_certified_by_ambiguous_field(self):
        s="SH600898";m={s:[{"type":"1","status":"0","ipoDate":"1996-01-01","outDate":"2025-02-10"}]}
        listed={"SH":{s:[{"ipo":"1996-01-01","out":"2025-02-10","name":"sample"}]}}
        meta={"records":[{"symbol":s,"day":"2025-02-11","year":2025,"metadata_review":"POSTDELIST_METADATA_HINT"}],
              "counts":{"POSTDELIST_METADATA_HINT":1}}
        self.assertEqual(X.review(meta,m,listed,{"SH":True})["counts"],{X.SH_MATCH:1})
        listed["SH"][s].append(dict(listed["SH"][s][0]))
        self.assertEqual(X.review(meta,m,listed,{"SH":True})["counts"],{"EXCHANGE_IDENTITY_AMBIGUOUS":1})

if __name__=="__main__":unittest.main()
