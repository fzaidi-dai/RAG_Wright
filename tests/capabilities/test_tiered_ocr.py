"""Issue 0009-WIRE: the tiered OCR parser -- fast OCR -> scan-quality gate -> VLM escalation for degraded pages
-> PARTIAL (unreadable_pages) for what even the VLM can't read. A `Parser` (convert(source)->DoclingDocument),
so it drops into the existing `parse(..., parser=)` seam. Hermetic: fake fast/VLM parsers, no docling, no API."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_wright.capabilities.parsing import (
    TieredOCRParser,
    _escalate_degraded_pages,
    _escalation_runs,
    _text_layer_pages,
)


def _real_doc(pages: dict[int, str]):
    """A real DoclingDocument with one text item per page (page provenance set), so `concatenate` and
    `assess_document` operate on it -- used to test PARSE-3 per-page escalation hermetically."""
    from docling_core.types.doc.base import BoundingBox, CoordOrigin
    from docling_core.types.doc.document import DoclingDocument, ProvenanceItem
    from docling_core.types.doc.labels import DocItemLabel

    doc = DoclingDocument(name="stub")
    for page_no, text in sorted(pages.items()):
        prov = ProvenanceItem(page_no=page_no, charspan=(0, len(text)),
                              bbox=BoundingBox(l=0, t=0, r=10, b=10, coord_origin=CoordOrigin.TOPLEFT))
        doc.add_text(label=DocItemLabel.TEXT, text=text, prov=prov)
    return doc


class _RangeParser:
    """A `Parser` with `parse_range`: serves a real DoclingDocument for the requested pages from a page->text map,
    recording the ranges it was asked for (to prove the VLM touched ONLY the degraded pages)."""

    def __init__(self, page_text: dict[int, str]) -> None:
        self.page_text = page_text
        self.ranges: list[tuple[int, int]] = []

    def convert(self, source):
        return _real_doc(self.page_text)

    def parse_range(self, source, page_range):
        self.ranges.append(page_range)
        s, e = page_range
        return _real_doc({p: self.page_text[p] for p in range(s, e + 1) if p in self.page_text})


def _minimal_pdf(text: str) -> bytes:
    """A valid single-page PDF carrying `text` as a real (Helvetica) text layer, with correct xref offsets --
    so `_text_layer_pages` (pypdfium2, no OCR) reads it back. Lets the threshold be tested without a PDF-gen lib."""
    esc = text.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET".encode("latin-1")
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    xref_pos = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)
    return bytes(out)

_REAL = ("shall not exceed the total fees paid by the Customer under this Agreement in the twelve months "
         "preceding the claim, and nothing in this clause limits either party for death or personal injury")
_INVENTED = "第一章 总则 第一条 为了加强和规范国家科学技术奖励工作"  # live: what a VLM wrote for an unreadable page
_GARBAGE = "upareaia aes jo sa ayo worse eas ss Pesioperann dae esp Al sone stm JO TPE cer ecm snd women pe"


def _item(text, page):
    return SimpleNamespace(text=text, prov=[SimpleNamespace(page_no=page)])


class _Doc:
    def __init__(self, items):
        self.items = items

    def iterate_items(self):
        return [(i, 0) for i in self.items]


class _FakeParser:
    def __init__(self, doc):
        self.doc = doc
        self.calls = 0

    def convert(self, source):
        self.calls += 1
        return self.doc


def test_readable_doc_is_not_escalated():
    fast = _FakeParser(_Doc([_item(_REAL, 1), _item(_REAL, 2)]))
    vlm = _FakeParser(_Doc([_item(_REAL, 1)]))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(Path("x.pdf"))
    assert doc is fast.doc and vlm.calls == 0                     # VLM never called on a readable doc
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == []


def test_degraded_page_escalates_to_vlm_and_the_vlm_reads_it():
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1), _item(_REAL, 2)]))   # page 1 is garbage OCR
    vlm = _FakeParser(_Doc([_item(_REAL, 1), _item(_REAL, 2)]))       # VLM reads it
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(Path("x.pdf"))
    assert doc is vlm.doc and vlm.calls == 1                          # escalated to the VLM doc
    assert p.report.escalated_pages == [1] and p.report.unreadable_pages == []


def test_unreadable_after_vlm_is_flagged_and_its_text_kept_without_a_judge():
    """GR-3b: with no product judge the engine cannot tell a correct read of a garbled scan from an invented page (both
    are a garbage first read and fluent vision text), so it loses nothing: the page is flagged and its text kept."""
    fast = _FakeParser(_real_doc({1: _GARBAGE}))
    vlm = _FakeParser(_real_doc({1: _INVENTED}))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(Path("x.pdf"))
    assert p.report.escalated_pages == [1] and p.report.unreadable_pages == [1]
    assert [item.text for item, _ in doc.iterate_items()] == [_INVENTED]


def test_a_page_the_judge_rejects_is_flagged_and_its_text_dropped():
    """GR-3a with GR-3b: a product's judge is what says a page is invented, and then none of it is ingested."""
    fast = _FakeParser(_real_doc({1: _GARBAGE}))
    vlm = _FakeParser(_real_doc({1: _INVENTED}))
    p = TieredOCRParser(fast=fast, vlm=vlm, judge=lambda page, ocr_text, vlm_text: False)
    doc = p.convert(Path("x.pdf"))
    assert p.report.unreadable_pages == [1]
    assert [item.text for item, _ in doc.iterate_items()] == []


def test_a_page_the_ocr_and_the_vlm_read_alike_is_readable():
    """GR-3a: a clean data sheet has few common English words, so the word check calls it garbage; two independent
    reads agreeing is evidence in any domain. Live, this page was reported unreadable."""
    sheet = "Fabric: single jersey, 180 gsm\nBursting strength 412 kPa\nPilling grade 4, 2000 cycles"
    fast = _FakeParser(_real_doc({1: sheet}))
    vlm = _FakeParser(_real_doc({1: sheet.replace("\n", " ")}))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    p.convert(Path("x.pdf"))
    assert p.report.escalated_pages == [1] and p.report.unreadable_pages == []


def test_only_the_unreadable_page_loses_its_vlm_text(monkeypatch):
    import rag_wright.capabilities.parsing as parsing

    monkeypatch.setattr(parsing, "_page_count", lambda source: 2)
    fast = _RangeParser({1: _GARBAGE, 2: _GARBAGE})
    vlm = _RangeParser({1: _REAL, 2: _INVENTED})                      # page 1 recovered, page 2 invented
    p = TieredOCRParser(fast=fast, vlm=vlm, judge=lambda page, ocr_text, vlm_text: vlm_text == _REAL)
    doc = p.convert(Path("x.pdf"))
    assert p.report.unreadable_pages == [2]
    assert [(item.prov[0].page_no, item.text) for item, _ in doc.iterate_items()] == [(1, _REAL)]



def test_a_document_that_was_not_ocrd_is_never_judged_unreadable():
    """GR-3a: a DOCX, spreadsheet, HTML or markdown parse carries its own text; no OCR ran, so there is no scan to
    judge. A short Word page ('Test report / Bursting strength 412 kPa.') was flagged unreadable before."""
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))
    fast.doc.origin = SimpleNamespace(mimetype=docx)
    vlm = _FakeParser(_Doc([_item(_REAL, 1)]))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    assert p.convert(Path("x.docx")) is fast.doc and vlm.calls == 0
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == []

# --- 0009-WIRE2: graceful degrade (default-on safety) -------------------------------------------

def test_graceful_degrade_when_no_vlm_configured(monkeypatch):
    # default-on: a degraded page with NO VLM key must NOT crash -- return the fast doc, flag PARTIAL
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))
    p = TieredOCRParser(fast=fast)  # no vlm injected + no key -> cannot escalate
    doc = p.convert(Path("x.pdf"))
    assert doc is fast.doc                                       # no crash; keep the fast doc
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == [1]  # flagged PARTIAL


# --- PARSE-1: text-layer-first (a born-digital page is authoritative; never OCR-escalate it) -----

def test_born_digital_page_is_not_escalated_even_when_the_ocr_gate_flags_it(monkeypatch):
    # PARSE-1 (NEONSYSTEMS): page 1 is a born-digital signature page -- sparse prose trips the OCR word-hit gate
    # ("degraded"), but it has an authoritative PDF TEXT LAYER, so it must NOT trigger a (whole-document) VLM
    # escalation. This is the 4-min false-positive on real contracts.
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_text_layer_pages", lambda source: {1})  # page 1 is born-digital
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))                          # OCR gate would flag it degraded
    vlm = _FakeParser(_Doc([_item(_REAL, 1)]))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(Path("x.pdf"))
    assert doc is fast.doc and vlm.calls == 0                               # NO VLM escalation: text layer wins
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == []


def test_scanned_page_without_text_layer_still_escalates(monkeypatch):
    # contrast: a genuine image-only page (no text layer) that is degraded MUST still escalate (unchanged).
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_text_layer_pages", lambda source: set())  # no born-digital pages
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))
    vlm = _FakeParser(_Doc([_item(_REAL, 1)]))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(Path("x.pdf"))
    assert doc is vlm.doc and vlm.calls == 1                                # still escalates a true scan
    assert p.report.escalated_pages == [1]


def test_text_layer_pages_recognizes_a_sparse_born_digital_page(tmp_path):
    # PARSE-2 (doc3): a sparse-but-real born-digital page (a schedule / signature page, ~100 chars) MUST count as
    # born-digital at the default threshold, so it is never VLM-escalated. doc3 pages 52-58 (91-179 chars) fell
    # below the old 200 threshold, so one gate false-positive triggered a whole-doc VLM escalation -> 600s deadline.
    sparse = tmp_path / "sparse.pdf"
    sparse.write_bytes(_minimal_pdf("Schedule A. The parties have executed this Agreement as of the date first "
                                    "written above by their duly authorized representatives."))
    assert _text_layer_pages(sparse) == {1}                     # protected at the (low) default threshold
    assert _text_layer_pages(sparse, min_chars=1000) == set()   # min_chars parameter mechanics


def test_text_layer_pages_excludes_a_near_empty_image_page(tmp_path):
    # a true image-only page extracts ~0 chars -> NOT born-digital -> still routed through OCR/VLM (unchanged).
    img = tmp_path / "img.pdf"
    img.write_bytes(_minimal_pdf("9"))
    assert _text_layer_pages(img) == set()


def test_mixed_pdf_escalates_only_the_imageless_page(monkeypatch):
    # a mixed PDF: page 1 born-digital (sparse -> gate flags it), page 2 a true scanned image (no text layer).
    # Only page 2 escalates; page 1's text layer is authoritative.
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_text_layer_pages", lambda source: {1})   # only page 1 is born-digital
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1), _item(_GARBAGE, 2)]))      # both flagged by the OCR gate
    vlm = _FakeParser(_Doc([_item(_GARBAGE, 1), _item(_REAL, 2)]))          # VLM reads page 2
    p = TieredOCRParser(fast=fast, vlm=vlm)
    p.convert(Path("x.pdf"))
    assert vlm.calls == 1 and p.report.escalated_pages == [2]               # page 1 (text layer) NOT escalated


def test_graceful_degrade_when_vlm_errors():
    class _BoomVlm:
        def convert(self, source):
            raise RuntimeError("openrouter 500")

    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))
    p = TieredOCRParser(fast=fast, vlm=_BoomVlm())
    doc = p.convert(Path("x.pdf"))
    assert doc is fast.doc and p.report.unreadable_pages == [1]  # VLM failed -> PARTIAL, no crash


# --- PARSE-3: per-page VLM escalation (VLM only the degraded pages, not the whole doc) ----------

def test_escalation_runs_isolates_degraded_pages_into_their_own_runs():
    # PARSE-3: a 63-page doc with page 31 degraded -> VLM touches ONLY page 31; good pages stay fast.
    assert _escalation_runs(63, {31}) == [(1, 30, False), (31, 31, True), (32, 63, False)]
    assert _escalation_runs(5, {1, 2}) == [(1, 2, True), (3, 5, False)]
    assert _escalation_runs(3, set()) == [(1, 3, False)]
    assert _escalation_runs(3, {1, 2, 3}) == [(1, 3, True)]           # fully-degraded -> one whole-doc VLM run
    assert _escalation_runs(5, {2, 4}) == [(1, 1, False), (2, 2, True), (3, 3, False), (4, 4, True), (5, 5, False)]


def test_escalate_degraded_pages_vlm_only_the_image_page(monkeypatch):
    # a 5-page born-digital doc with ONE genuine image page (3): the VLM must touch only page 3, the fast parser
    # the good runs, and the merged doc must carry all 5 pages in order with page 3's VLM text.
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_page_count", lambda source: 5)
    fast = _RangeParser({1: "good clause one shall apply", 2: "good clause two shall apply",
                         4: "good clause four shall apply", 5: "good clause five shall apply"})
    vlm = _RangeParser({3: "the VLM recovered readable text for the scanned page three"})
    merged = _escalate_degraded_pages(Path("x.pdf"), fast, vlm, [3])
    assert vlm.ranges == [(3, 3)]                                     # VLM escalated ONLY the image page
    assert fast.ranges == [(1, 2), (4, 5)]                            # fast parsed the good runs
    pages = sorted(p.page_no for t in merged.texts for p in t.prov)
    assert pages == [1, 2, 3, 4, 5]                                   # every page present, in order
    assert any("VLM recovered" in t.text for t in merged.texts)      # page 3 came from the VLM


def test_escalate_degraded_pages_falls_back_to_whole_doc_without_page_range(monkeypatch):
    # a parser lacking parse_range (or an unknown page count) -> whole-document VLM (prior behavior preserved).
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_page_count", lambda source: 0)   # unknown page count
    fast = _FakeParser(_Doc([_item(_GARBAGE, 1)]))
    vlm = _FakeParser(_Doc([_item(_REAL, 1)]))                       # no parse_range -> fallback
    doc = _escalate_degraded_pages(Path("x.pdf"), fast, vlm, [1])
    assert doc is vlm.doc and vlm.calls == 1                         # whole-doc convert fallback


# --- PS-46 (TexWright 2026-10-15): a blank page is never sent to the VLM -------------------------

def _two_page_pdf_with_a_blank_second_page(text: str) -> bytes:
    """A valid 2-page PDF: page 1 carries `text` as a text layer, page 2 has no content at all (pure white)."""
    esc = text.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET".encode("latin-1")
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R 6 0 R]/Count 2>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    xref_pos = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)
    return bytes(out)


def test_a_blank_page_is_not_escalated_to_the_vlm(tmp_path):
    # TexWright: a real PDF whose page 2 is pure white. The fast parse reads page 1 and nothing on page 2; the
    # gate used to call page 2 degraded (a white page is "blurry"), send it to the VLM, and keep what the VLM
    # invented. A page with no ink has nothing to read: never escalated, never flagged needs-rescan.
    pdf = tmp_path / "blank-tail.pdf"
    pdf.write_bytes(_two_page_pdf_with_a_blank_second_page(_REAL))
    fast = _FakeParser(_Doc([_item(_REAL, 1)]))
    vlm = _FakeParser(_Doc([_item(_REAL, 1), _item("Minutes of the annual meeting, attended by", 2)]))
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(pdf)
    assert doc is fast.doc and vlm.calls == 0
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == []
    assert p.report.blank_pages == [2]


def test_a_blank_page_beside_a_degraded_page_escalates_only_the_degraded_one(tmp_path, monkeypatch):
    # page 1 is a degraded scan (no text layer, garbage OCR), page 2 is blank: only page 1 goes to the VLM.
    import rag_wright.capabilities.parsing as parsing
    monkeypatch.setattr(parsing, "_text_layer_pages", lambda source: set())  # page 1 behaves as a scan
    pdf = tmp_path / "scan-and-blank.pdf"
    pdf.write_bytes(_two_page_pdf_with_a_blank_second_page(_REAL))
    fast = _RangeParser({1: _GARBAGE})
    vlm = _RangeParser({1: _REAL, 2: "Minutes of the annual meeting, attended by"})
    p = TieredOCRParser(fast=fast, vlm=vlm)
    doc = p.convert(pdf)
    assert vlm.ranges == [(1, 1)]                                       # the blank page never reached the VLM
    assert p.report.escalated_pages == [1] and p.report.blank_pages == [2]
    assert not any("Minutes" in t.text for t in doc.texts)


@pytest.mark.parse
def test_a_real_parse_reports_a_blank_page_and_escalates_nothing(tmp_path, monkeypatch):
    # live (docling): the real fast parse + page render of a PDF with a pure-white second page. No VLM is
    # configured, so before PS-46 page 2 surfaced as unreadable (needs-rescan); with one, it was escalated.
    for var in ("OPENROUTER_API_KEY", "VLLM_BASE_URL", "VLLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    pdf = tmp_path / "blank-tail.pdf"
    pdf.write_bytes(_two_page_pdf_with_a_blank_second_page(_REAL))
    p = TieredOCRParser()
    p.convert(pdf)
    assert p.report.blank_pages == [2]
    assert p.report.escalated_pages == [] and p.report.unreadable_pages == []


def test_dropping_an_unreadable_page_keeps_what_lies_on_a_readable_one():
    """GR-3a review: a list item on a readable page nested under one on the unreadable page survives, and a table
    spanning both pages is kept."""
    from docling_core.types.doc.base import BoundingBox, CoordOrigin
    from docling_core.types.doc.document import DoclingDocument, ProvenanceItem, TableData
    from docling_core.types.doc.labels import DocItemLabel

    from rag_wright.capabilities.parsing import _drop_pages

    def prov(page):
        return ProvenanceItem(page_no=page, charspan=(0, 1),
                              bbox=BoundingBox(l=0, t=0, r=10, b=10, coord_origin=CoordOrigin.TOPLEFT))

    doc = DoclingDocument(name="stub")
    parent = doc.add_text(label=DocItemLabel.TEXT, text="invented", prov=prov(2))
    doc.add_text(label=DocItemLabel.TEXT, text="real child", prov=prov(3), parent=parent)
    doc.add_text(label=DocItemLabel.TEXT, text="invented alone", prov=prov(2))
    table = doc.add_table(data=TableData(num_rows=0, num_cols=0), prov=prov(2))
    table.prov.append(prov(3))
    _drop_pages(doc, [2])
    texts = [getattr(i, "text", "table") for i, _ in doc.iterate_items()]
    assert "invented alone" not in texts and "real child" in texts and "table" in texts


def test_a_product_page_judge_overrides_the_engine_verdict():
    """GR-3a: what counts as an invented page is domain knowledge, so the product's judge has the last word on every
    escalated page. Fluent English the word check passes is rejected; a sheet the engine doubts is accepted."""
    fluent = ("The parties agree that the supplier shall deliver all of the goods to the buyer within thirty days "
              "of the order and that any claim must be made in writing")
    fast = _FakeParser(_real_doc({1: "jo sa ayo", 2: _GARBAGE}))
    vlm = _FakeParser(_real_doc({1: fluent, 2: "Bursting strength 412 kPa, 180 gsm"}))
    calls = []

    def lab_report(page, ocr_text, vlm_text):
        calls.append((page, ocr_text, vlm_text))
        return "kPa" in vlm_text

    p = TieredOCRParser(fast=fast, vlm=vlm, judge=lab_report)
    doc = p.convert(Path("x.pdf"))
    assert p.report.unreadable_pages == [1]
    assert [i.text for i, _ in doc.iterate_items()] == ["Bursting strength 412 kPa, 180 gsm"]
    assert calls == [(1, "jo sa ayo", fluent), (2, _GARBAGE, "Bursting strength 412 kPa, 180 gsm")]
