# ADR-0158: PDF parses can run in worker processes

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0138 (the one-at-a-time PDF parse this amends),
ADR-0124 (`build_ingestion`), ADR-0155 and ADR-0157 (`page_judge`), PS-30

## Context

pdfium is not thread-safe, so ADR-0138 runs PDF parses one at a time in the process, behind one lock. Two costs
follow: PDFs never parse side by side, and a native crash inside pdfium ends the whole ingest. PS-30 asked for an
optional pool of worker processes for the PDF parse only.

## Decision

1. `IngestionTuning.parse_processes` (default 0: in the process, as ADR-0138 has it). With N > 0, an `aingest` run
   sends each PDF's parse to a pool of N worker processes; other formats parse in the process. The pool lives for
   the run.
2. Workers are spawned, never forked (a fork of a process that has loaded torch or Metal is not safe). Each owns its
   pdfium and docling models, writes the usual parse cache and returns the parsed document.
3. A worker cannot see the parent's context, so each job carries the workspace's resolved models and the vision
   model's registered profile. `page_judge` must then be a module-level function; `build_ingestion` and `aingest`
   refuse one a worker cannot receive.
4. A native crash breaks the whole pool and every parse in flight. Each document it took down is retried once in a
   worker of its own; the one that crashes again is dead-lettered (`ParseWorkerCrashed`) and the rest land. The
   shared pool is replaced for the documents after it.

## Consequences

ADR-0138 carries **Amended by: ADR-0158**. Each worker costs about 1 to 2 GB and a few seconds to load its models.
Measured on six small PDFs, three at a time: 9.8 to 10.9 s in the process, 7.4 to 7.5 s with three workers, the
same report and spans either way. A script that starts an ingest with workers must run it under
`if __name__ == "__main__":`, as Python's spawn requires (a worker imports the main module); a server or a test runner
already does.
