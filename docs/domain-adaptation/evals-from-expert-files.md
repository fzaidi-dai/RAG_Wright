# Evals from your experts' files

Domain experts often already label documents in spreadsheets. This is how those files become gold sets without
retyping. The pieces are in [Evals](../evals.md); the method is the `creating-evals` skill.

## 1. Agree the file

One row per case, one column per field, a header row. Notes above the header and blank rows are fine; merged cells
and labels written as colours are not. Ask for an **id** column (stable ids; otherwise the row position is the id),
the **input** and **expected** columns (several expected columns become one `{column: value}` record), a **group**
column naming the source document so a split never puts one document on both sides, and optionally a
**provenance** column (`hand`, `silver`, `generated`).

## 2. Import it

```python
from rag_wright.api import GoldMapping, load_gold_set

mapping = GoldMapping(id="Test ID", input="Report text", expected=["Fabric", "GSM", "Result"], group="Report")
gold = load_gold_set("gold/lab_reports_labels.xlsx", mapping, name="lab-report-extraction", version="2026-10-12")
```

Headers match ignoring case and repeated spaces. Every visible sheet holding the mapped columns is read; `sheet=`
names one (a hidden sheet is read only when named). A missing column, a row without its id, a duplicate id or an
unknown provenance raises `GoldImportError` with the sheet and row. In a backend, `aload_gold_set(IngestSource(data=...,
name=...), mapping, ...)` imports an upload.

## 3. Keep it local

A gold set is `local_only` by default, and the Langfuse backend refuses it before sending anything. Keep the files
and saved reports out of git; version them with the gold set's `version`.

## 4. Run, keep, compare

Pick the scorer for the capability's kind, run `arun_eval`, save the `EvalReport` with the gold version, and compare
runs. When experts correct a label, bump the version and `rescore_eval` the saved reports before calling anything a
model regression.
