# ADR-0152: An ingestion job's record, status tools and cancel belong to the product

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0050 (the parts this amends), ADR-0124 (the
resumable `aingest`), GR-2 (`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0050 made ingestion an async LangGraph run, and most of it was built: the run graph, fan-out per document,
resume by `run_id` (`aingest(..., checkpointer=, run_id=)`), and a report in which every dead-lettered document and
every failed unit is named. Three of its parts were never built in the engine: an `IngestionJob` record, the
`submit_ingestion` / `get_ingestion_status` MCP tools, and cancelling a run through `interrupt()`. Products built them
on their own side instead. The shipped `building-a-product-backend` skill says so: "The product owns the job
lifecycle end to end: the record, its status, stage, counts and tenancy", and the unit of queuing is one item.

## Decision

The engine runs ingestion and reports on it; the product owns the job around it. The engine provides `aingest` with
a `run_id` and a checkpointer (so an interrupted run resumes) and the `IngestionReport` it returns. A product keeps
the job record, its status and tenancy, exposes its own status tools, and cancels by stopping its worker; it resumes
with the same `run_id`. ADR-0050's three unbuilt parts are not engine work.

## Consequences

ADR-0050 now carries **Amended by: ADR-0152**. A product that needs a job runner follows the
`building-a-product-backend` skill's "Jobs" section.
