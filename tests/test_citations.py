from pathlib import Path
import copy
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import citations as c
from hardware_agent import HardwareAgent


def make_pdf(path, pages):
    """Write a minimal valid PDF with one line of Helvetica text per entry in `pages`."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = " ".join(f"({t}) Tj 0 -16 Td" for t in text.split("\n"))
        stream = f"BT /F1 11 Tf 40 760 Td {lines} ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(out)


SHEET = {
    "schema": "sunday.component-sheet/v1", "id": "acme-ldo-33", "category": "voltage_regulator",
    "identity": {"manufacturer": "Acme", "part_number": "LDO-33"},
    "absolute_maximum": {"VIN": {"max": 16, "unit": "V", "kind": "stated", "source": "src-1", "page": 2}},
    "electrical": {
        "VOUT": {"min": 3.234, "typ": 3.3, "max": 3.366, "unit": "V", "kind": "stated", "source": "src-1", "page": 2},
        "dropout": {"max": 0.5, "unit": "V", "kind": "stated", "source": "src-1", "page": 3},
        "IQ": {"typ": 5, "unit": "mA", "kind": "stated", "source": "src-1", "page": 3},
        "ratio": {"kind": "derived", "min": 1.1, "unit": "", "derived": {"formula": "x"}}},
    "sources": [{"id": "src-1", "type": "datasheet", "url": "https://example.com/ldo.pdf", "title": "LDO-33", "revision": "Rev A, 2026"}],
}
PAGES = ["Acme LDO-33 Low dropout regulator", "Absolute maximum VIN 16 V\nVOUT 3.234 3.300 3.366 V",
         "Dropout .5 V at 800 mA\nQuiescent current 5 mA"]


PDF_READER = importlib.util.find_spec('pypdf') is not None


NEEDS_PDF_READER = unittest.skipUnless(PDF_READER, 'Optional pypdf absent (requirements-mcp.txt); PDF text not tested')


class CitationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pdf = Path(self.tmp.name) / "ldo.pdf"
        make_pdf(self.pdf, PAGES)

    def tearDown(self):
        self.tmp.cleanup()

    def test_number_forms(self):
        self.assertTrue(c._found(3.3, "VOUT 3.300 V"))
        self.assertTrue(c._found(0.5, "Dropout .5 V"))
        self.assertTrue(c._found(-0.3, "min -0.3 V"))
        self.assertTrue(c._found(1000, "1,000 cycles"))
        self.assertFalse(c._found(3.3, "33 V"))
        self.assertFalse(c._found(5, "15 mA"))
        self.assertFalse(c._found(1.2, "1.25 V"))

    @NEEDS_PDF_READER
    def test_correct_sheet_verifies(self):
        r = c.verify_sheet(SHEET, {"src-1": self.pdf})
        self.assertTrue(r["passed"], r["problems"])
        self.assertEqual({"verified": 4}, r["counts"])  # derived values are not page checks

    @NEEDS_PDF_READER
    def test_wrong_number_and_wrong_page_are_caught(self):
        bad = copy.deepcopy(SHEET)
        bad["electrical"]["IQ"]["typ"] = 50
        bad["electrical"]["dropout"]["page"] = 2
        r = c.verify_sheet(bad, {"src-1": self.pdf})
        self.assertFalse(r["passed"])
        status = {p["path"]: p["status"] for p in r["problems"]}
        self.assertEqual("not_found", status["electrical.IQ"])
        self.assertEqual("page_mismatch", status["electrical.dropout"])

    @NEEDS_PDF_READER
    def test_page_offset_and_citation_note(self):
        shifted = copy.deepcopy(SHEET)
        for v in (shifted["absolute_maximum"]["VIN"], shifted["electrical"]["VOUT"]):
            v["page"] = 1
        for v in (shifted["electrical"]["dropout"], shifted["electrical"]["IQ"]):
            v["page"] = 2
        shifted["sources"][0]["page_offset"] = 1
        self.assertTrue(c.verify_sheet(shifted, {"src-1": self.pdf})["passed"])
        noted = copy.deepcopy(SHEET)
        noted["electrical"]["IQ"].update(typ=5000, unit="µA", citation_note="printed as 5 mA")
        r = c.verify_sheet(noted, {"src-1": self.pdf})
        self.assertTrue(r["passed"])
        self.assertEqual(1, r["counts"]["explained"])

    @NEEDS_PDF_READER
    def test_extract_marks_pages_and_finds_terms(self):
        out = c.extract(self.pdf, find=["Quiescent"])
        self.assertEqual([3], out["pages"])
        self.assertIn("=== PDF page 3 ===", out["text"])

    @NEEDS_PDF_READER
    def test_submit_rejects_miscited_sheet_and_stamps_good_one(self):
        agent = HardwareAgent(ROOT, self.tmp.name)
        url = SHEET["sources"][0]["url"]
        response = io.BytesIO(self.pdf.read_bytes())
        response.geturl = lambda: url
        with patch.object(c.urllib.request, "urlopen", return_value=response):
            _, digest = agent._pdf(url)
        elsewhere = copy.deepcopy(SHEET)
        elsewhere["sources"][0]["url"] = "https://example.com/other.pdf"
        unmatched = agent.verify_part_citations(sheet=elsewhere, pdfs={"src-1": str(self.pdf)})
        self.assertEqual("local_copy_unreviewed", unmatched["status"])
        self.assertFalse(unmatched["passed"])
        bad = copy.deepcopy(SHEET)
        bad["electrical"]["IQ"]["typ"] = 50
        r = agent.submit_part_sheet(bad, pdfs={"src-1": str(self.pdf)})
        self.assertEqual("REJECTED_CITATIONS", r["status"])
        ok = agent.submit_part_sheet(copy.deepcopy(SHEET), pdfs={"src-1": str(self.pdf)})
        self.assertIn(ok["status"], ("SAVED", "SAVED_INCOMPLETE"))
        saved = json.loads(Path(ok["path"]).read_text(encoding="utf-8"))
        stamp = saved["review"]["citations"]
        self.assertEqual(4, stamp["values_checked"])
        self.assertEqual("verified_local_copy", stamp["status"])
        self.assertEqual({"origin": "local", "url": url, "sha256": digest, "binding": "url_download", "verified": 4},
                         stamp["provenance"]["src-1"])

    @NEEDS_PDF_READER
    def test_numbers_only_pdf_cannot_pass_parts_gate(self):
        agent = HardwareAgent(ROOT, self.tmp.name)
        sheet = copy.deepcopy(agent.get_part_sheet("onsemi-pn2222a")["content"])
        sheet["id"] = "acme-fake-npn"
        sheet["identity"].update(manufacturer="Acme", part_number="FAKE-NPN-1")
        offsets = {source["id"]: source.get("page_offset", 0) for source in sheet["sources"]}
        pages = {}
        for row in c.verify_sheet(sheet, {})["results"]:
            source = row["source"]
            page = row["page"] + offsets[source]
            pages.setdefault(source, {}).setdefault(page, []).extend(map(str, row["numbers"].values()))
        paths = {}
        for source, numbers in pages.items():
            path = Path(self.tmp.name) / f"{source}.pdf"
            make_pdf(path, [" ".join(numbers.get(page, [])) for page in range(1, max(numbers) + 1)])
            paths[source] = str(path)
        self.assertEqual(41, c.verify_sheet(sheet, paths)["counts"]["verified"])
        submitted = agent.submit_part_sheet(sheet, pdfs=paths)
        self.assertEqual("local_copy_unreviewed", submitted["citations"]["status"])
        self.assertEqual(0, submitted["citations"]["checked"])
        self.assertIn("manufacturer and part number", submitted["citations"]["unavailable_sources"]["src-1"])
        bom = [{"id": "switch", "part": "FAKE-NPN-1", "sheet": sheet["id"], "category": "transistor_bjt"}]
        status, _, rows = agent._review_parts_gated({"parts": [{"id": "switch"}]}, bom, {}, {"measurements": []}, (), {})
        self.assertNotEqual("PASS", status[0])
        self.assertNotEqual("PASS", rows[0]["status"])

    def test_local_pdf_path_and_format_are_checked(self):
        state = Path(self.tmp.name) / "state"
        state.mkdir()
        agent = HardwareAgent(ROOT, state)
        inside = state / "not.pdf"
        inside.write_text("Not a PDF", encoding="utf-8")
        for path, reason in ((self.pdf, "private state"), (state / ".." / "ldo.pdf", "traversal"), (inside, "not a PDF")):
            with self.subTest(path=path):
                report = agent.verify_part_citations(sheet=SHEET, pdfs={"src-1": str(path)})
                self.assertIn(reason, report["unavailable_sources"]["src-1"])
                self.assertFalse(report["passed"])

    def test_unreachable_source_is_saved_as_unverified(self):
        agent = HardwareAgent(ROOT, self.tmp.name)
        sheet = copy.deepcopy(SHEET)
        sheet["id"] = "acme-ldo-33-web"
        r = agent.submit_part_sheet(sheet, pdfs={"src-1": str(Path(self.tmp.name) / "missing.pdf")})
        saved = json.loads(Path(r["path"]).read_text(encoding="utf-8"))
        self.assertEqual("unverified", saved["review"]["citations"]["status"])

    def test_library_sheets_carry_a_citation_stamp(self):
        agent = HardwareAgent(ROOT, self.tmp.name)
        for s in agent.list_part_sheets()["sheets"]:
            self.assertTrue(s["citations_checked"], f"{s['id']} has no citation check; run scripts/citations.py --stamp")


if __name__ == '__main__':
    unittest.main()
