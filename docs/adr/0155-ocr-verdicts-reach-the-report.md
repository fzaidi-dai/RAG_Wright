# ADR-0155: Unreadable OCR pages reach the ingest report, and only OCR'd pages are judged

**Status:** accepted · **Date:** 2026-12-06 · **Amended by:** ADR-0157 · **Related:** ADR-0062 and ADR-0075 (the tiered OCR this amends), GR-3a
(`docs/specs/engine-slimming/plan.md`)

## Context

ADR-0062 said a page the tiered OCR cannot read, even with the vision model, is flagged PARTIAL in the ingest report.
The parse recorded those pages (`SourceDocument.ocr_unreadable_pages`), but `DocumentReport` never carried them, so a
caller of `build_ingestion` could not see them. Surfacing them, and a live run on scans, exposed three faults that
the missing field had hidden:

1. A DOCX attached to a PDF was reported unreadable. The gate judged its page although no OCR ran on it.
2. A clean scanned data sheet was reported unreadable. The OCR and the vision model read identical text, but the
   gate's common-English-word rate scored 'jersey, 180 gsm, 412 kPa' 0.06, under its 0.08 bar.
3. On a badly degraded scan the vision model wrote a regulation in Chinese that was not on the page. The page was
   flagged, and the invented text was still ingested.

## Decision

1. `DocumentReport.ocr_unreadable_pages` lists the pages to rescan; the rest of the document lands.
2. The gate judges only a parse that came through OCR: a PDF or an image, or a parse with no recorded origin. A DOCX,
   spreadsheet, HTML or markdown parse is its own text.
3. After escalation, a page is readable when the vision model's text agrees with the first read (similarity at least
   0.9, case and whitespace aside), or when it passes the gate as before. Two independent reads that match are
   evidence in any domain.
4. What the vision model wrote for a page still unreadable is dropped (an item lying wholly on such pages; one
   with readable content beneath it stays). The page is reported, never ingested.
5. The product can set the rule. What an invented page looks like is domain knowledge, so
   `IngestionTuning.page_judge(page, ocr_text, vlm_text) -> bool` replaces the engine's verdict on every escalated
   page. Without it the engine uses agreement, then the word rate.

## Consequences

ADR-0062 and ADR-0075 carry **Amended by: ADR-0155**. Without a judge, when the first read is empty an invented
page in fluent English can still pass the word rate; a product that meets this sets `page_judge` (live: a judge
expecting test-report fields rejected the vision model's invented equations on a degraded scan). The verdict is
cached with the parse. Two reads that echo the same gibberish would agree; with two different engines that is
unlikely.
