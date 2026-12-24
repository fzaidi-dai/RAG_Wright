"""Judged turns made into eval cases: written to a file a reviewer completes, and read back as a `GoldSet`.

**The right answer comes from the reviewer**, as an expected result or the name of one of the product's checks. The file
is written with both empty, for the turns judged right too, and a case that comes back with neither is refused.

A file is of one tenant, unless every case in it may be used for others. The set is `local_only`, and each case names the
runs it came from, so when a tenant's runs are deleted, its cases can be found and deleted too.
"""

from __future__ import annotations

import io
import json
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import Any

from rag_wright.api import GoldImportError, GoldItem, GoldMapping, GoldSet, IngestSource, load_gold_set
from rag_wright.harness.judged import JudgedTurn

#: The most a spreadsheet's cell holds, in UTF-16 units.
LONGEST_CELL = 32_767
TO_COMPLETE = ("Expected", "Check")
#: Each column, and how wide a spreadsheet shows it.
_COLUMNS = {"ID": 18, "Request": 50, "Earlier turns": 40, "Questions": 40, "Answer": 50, "Judged": 10, "Why": 40,
            "Expected": 50, "Check": 20, "Conversation": 18, "Scope": 20, "Run": 20, "Turn": 6, "All runs": 20,
            "Cross-tenant use": 10}
_INPUT = ("Request", "Earlier turns", "Questions")
_MAPPING = GoldMapping(id="ID", input=list(_INPUT), expected="Expected", group="Conversation",
                       metadata=[name for name in _COLUMNS if name not in (*_INPUT, "ID", "Expected", "Conversation")])


def write_cases(turns: Iterable[JudgedTurn], path: str | Path) -> int:
    """Write `turns` to a new `.xlsx` or `.jsonl` file, for a reviewer to complete, and return how many cases it has. The
    same request judged wrong in one run and right in another is one case, the wrong one.

    Raises `FileExistsError` rather than write over a reviewer's work, and `ValueError` for no turns, for turns of
    several tenants that may not be mixed, and for text a spreadsheet cannot hold whole (a `.jsonl` file can)."""
    path = Path(path)
    if path.suffix.lower() not in (".xlsx", ".jsonl"):
        raise ValueError(f"cases are written to .xlsx or .jsonl, not {path.name!r}")
    cases: dict[str, tuple[JudgedTurn, list[str]]] = {}
    for turn in sorted(turns, key=lambda turn: turn.verdict.passed is True):  # the wrong ones first
        _, runs = cases.setdefault(turn.id, (turn, []))
        runs += [run for run in (turn.run_id, *turn.repeats) if run not in runs]
    if not cases:
        raise ValueError("there are no turns to write")
    _refuse_a_mix((turn.scope, turn.cross_tenant_use) for turn, _ in cases.values())
    rows = [_row(turn, runs) for turn, runs in cases.values()]
    data = _workbook(rows) if path.suffix.lower() == ".xlsx" else "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
    with path.open("xb") as file:
        file.write(data)
    return len(rows)


def load_cases(source: str | Path | IngestSource, *, name: str, version: str, checks: Collection[str] = ()) -> GoldSet:
    """The completed file as a gold set. `checks` are the names of the product's own checks, the only ones a case may name.

    An item's `input` is `{"request", "earlier", "questions"}`, its `expected` is what the reviewer wrote or `None`, and
    its `metadata` has the `check`, and the `scope`, `run_id`, `turn` and `runs` it came from. Raises `GoldImportError`
    for a case with neither an expected result nor a check, naming every one, and for anything else that would make the
    set wrong. A reviewer leaves a case out by deleting its row."""
    read = load_gold_set(source, _MAPPING, name=name, version=version)
    items = [_item(item) for item in read.items]
    if empty := [item.id for item in items if item.expected is None and item.metadata["check"] is None]:
        raise GoldImportError(f"neither an expected result nor a check: {', '.join(empty)}")
    if unknown := sorted({item.metadata["check"] for item in items} - {None, *checks}):
        raise GoldImportError(f"no such check: {', '.join(unknown)} (checks: {', '.join(sorted(checks)) or 'none'})")
    try:
        _refuse_a_mix((tuple(item.metadata["scope"]), item.metadata["cross_tenant_use"]) for item in items)
    except ValueError as mixed:
        raise GoldImportError(str(mixed)) from mixed
    return GoldSet(name=name, version=version, items=items)


def _refuse_a_mix(cases: Iterable[tuple[tuple[str, ...], bool]]) -> None:
    cases = list(cases)
    if len({scope[0] for scope, _ in cases}) > 1 and not all(for_others for _, for_others in cases):
        raise ValueError("cases of several tenants, and not every one may be used for others")


def _row(turn: JudgedTurn, runs: list[str]) -> dict[str, Any]:
    return {
        "ID": turn.id, "Request": turn.request,
        "Earlier turns": [{"request": request, "answer": answer} for request, answer in turn.earlier],
        "Questions": [{"question": question, "answer": answer} for question, answer in turn.asked],
        "Answer": turn.answer, "Judged": "right" if turn.verdict.passed else "wrong", "Why": turn.verdict.why,
        "Expected": "", "Check": "", "Conversation": turn.conversation, "Scope": list(turn.scope), "Run": turn.run_id,
        "Turn": turn.turn, "All runs": runs, "Cross-tenant use": turn.cross_tenant_use,
    }


def _item(item: GoldItem) -> GoldItem:
    held = item.metadata
    scope, runs = _listed(item, "Scope", held["Scope"]), _listed(item, "All runs", held["All runs"])
    if not scope or not held["Run"] or not str(held["Turn"] or "").isdigit():
        raise GoldImportError(f"{held['source']}: a case says which run and turn it came from (Scope, Run, Turn)")
    if not item.input["Request"]:
        raise GoldImportError(f"{held['source']}: no Request")
    return item.model_copy(update={
        "input": {"request": item.input["Request"],
                  "earlier": _listed(item, "Earlier turns", item.input["Earlier turns"], ("request", "answer")),
                  "questions": _listed(item, "Questions", item.input["Questions"], ("question", "answer"))},
        "expected": None if item.expected == "" else item.expected,
        "metadata": {"check": held["Check"] or None, "scope": scope, "run_id": held["Run"], "turn": int(held["Turn"]),
                     "runs": runs, "judged": held["Judged"], "why": held["Why"], "answer": held["Answer"],
                     "cross_tenant_use": str(held["Cross-tenant use"]).lower() == "true", "source": held["source"]}})


def _listed(item: GoldItem, column: str, held: Any, keys: tuple[str, ...] = ()) -> list[Any]:
    """A column that holds a list, as JSON in a spreadsheet: of texts, or of records with exactly these `keys`."""
    def as_written(one: Any) -> bool:
        if not keys:
            return isinstance(one, str)
        return isinstance(one, dict) and set(one) == set(keys) and all(isinstance(text, str) for text in one.values())

    try:
        found = json.loads(held) if isinstance(held, str) else held
    except ValueError:
        found = None
    if not isinstance(found, list) or not all(map(as_written, found)):
        raise GoldImportError(f"{item.metadata['source']}: {column} is no longer the list it was written as")
    return found


def _workbook(rows: list[dict[str, Any]]) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Cases"
    sheet.append(list(_COLUMNS))
    for column, (name, width) in zip(sheet.iter_cols(max_row=1), _COLUMNS.items()):
        column[0].font = Font(bold=True)
        if name in TO_COMPLETE:
            column[0].fill = PatternFill("solid", fgColor="FFF2CC")
        sheet.column_dimensions[column[0].column_letter].width = width
    sheet.freeze_panes = "B2"
    for at, row in enumerate(rows, 2):
        for column, (name, value) in enumerate(row.items(), 1):
            text = json.dumps(value, ensure_ascii=False, indent=1) if isinstance(value, list) else str(value)
            cell = sheet.cell(at, column)
            if len(text.encode("utf-16-le")) // 2 > LONGEST_CELL or openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE.search(text):
                raise ValueError(f"case {row['ID']}: a spreadsheet cannot hold its {name} whole; write a .jsonl file")
            cell.value, cell.data_type = text, "s"  # text, also when it begins as a formula does
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    held = io.BytesIO()
    book.save(held)
    return held.getvalue()
