# ADR-0157: Without a product's judge, an unreadable page's vision text is kept and flagged

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0155 (decision 4, which this amends), GR-3b
(`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0155 decision 4 dropped what the vision model wrote for a page still unreadable after escalation, after a live
run where the model invented a regulation for a degraded scan. A page is still unreadable when the vision text
neither agrees with the first OCR read nor passes the common-word rate. Two different pages reach that state the
same way: an invented page, and a correct read of a scan so garbled that the first read shares nothing with it (a
data sheet has few common words, so the rate cannot rescue it). The engine cannot tell them apart without the
domain's knowledge; dropping by default loses the correct read silently. (TexWright's degraded lab page was checked
live: its first read is close enough to agree, three runs of three, so it is kept either way.)

## Decision

Without an `IngestionTuning.page_judge`, a page still unreadable after the vision model keeps its vision text and is
listed in `DocumentReport.ocr_unreadable_pages`: nothing is lost, and the flag says the text needs checking. When a
product's judge rejects a page, its vision text is dropped (as ADR-0155 decision 4 had it). The rest of ADR-0155
stands.

## Consequences

ADR-0155 carries **Amended by: ADR-0157**. A product that wants invented text kept out sets a `page_judge` that knows
its documents; one that does not reads `ocr_unreadable_pages` to find pages to check.
