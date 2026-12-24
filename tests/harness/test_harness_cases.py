"""EF-2: judged turns made into eval cases by a reviewer (docs/specs/agent-run-evals/plan.md)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from rag_wright.api import GoldImportError, IngestSource
from rag_wright.harness import JudgedTurn, RunVerdict, load_cases, write_cases
from rag_wright.harness.cases import LONGEST_CELL

WRONG = JudgedTurn(scope=("mill", "ss26"), run_id="r1", turn=2, request="And twill?",
                   earlier=(("Match poplin.", "Poplin.\nAt 140 gsm."),), asked=(("Which mill?", "Brightloom"),),
                   answer="Twill at 90 gsm.", verdict=RunVerdict(passed=False, by="a reviewer", why="Wrong weight."),
                   cross_tenant_use=False, repeats=("r0",))
RIGHT = dataclasses.replace(WRONG, run_id="r2", turn=1, request="Match poplin.", earlier=(), asked=(), repeats=(),
                            answer="Poplin.", verdict=RunVerdict(passed=True, by="a reviewer"))


@pytest.fixture(params=["xlsx", "jsonl"])
def file(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    return tmp_path / f"cases.{request.param}"


def _complete(file: Path, **by_request: dict[str, Any]) -> None:
    """What a reviewer does: open the file, fill in cells, save it. A request given `None` has its row deleted."""
    by_request = {request.replace("_", " "): cells for request, cells in by_request.items()}
    if file.suffix == ".jsonl":
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        kept = [row | (by_request.get(row["Request"]) or {}) for row in rows
                if by_request.get(row["Request"], {}) is not None]
        file.write_text("".join(json.dumps(row) + "\n" for row in kept))
        return
    book = openpyxl.load_workbook(file)
    sheet = book.active
    header = [cell.value for cell in sheet[1]]
    for row in reversed(list(sheet.iter_rows(min_row=2))):
        cells = by_request.get(row[header.index("Request")].value, {})
        if cells is None:
            sheet.delete_rows(row[0].row)
            continue
        for name, value in cells.items():
            row[header.index(name)].value = value
    book.save(file)


def _load(file: Path, **more: Any) -> Any:
    return load_cases(file, name="wrong answers", version="1", **more)


def test_A_COMPLETED_FILE_COMES_BACK_AS_A_GOLD_SET(file: Path) -> None:
    assert write_cases([WRONG, RIGHT], file) == 2
    _complete(file, **{"And twill?": {"Expected": "Twill at 120 gsm."}, "Match poplin.": {"Check": "names_a_cloth"}})
    gold = _load(file, checks=["names_a_cloth"])

    twill, poplin = gold.items
    assert gold.local_only and (twill.id, poplin.id) == (WRONG.id, RIGHT.id)
    assert twill.input == {"request": "And twill?", "earlier": [{"request": "Match poplin.", "answer": "Poplin.\nAt 140 gsm."}],
                           "questions": [{"question": "Which mill?", "answer": "Brightloom"}]}
    assert (twill.expected, twill.metadata["check"]) == ("Twill at 120 gsm.", None)
    assert (poplin.expected, poplin.metadata["check"]) == (None, "names_a_cloth")
    held = twill.metadata
    assert (held["scope"], held["run_id"], held["turn"], held["runs"]) == (["mill", "ss26"], "r1", 2, ["r1", "r0"])
    assert (held["judged"], held["why"], held["answer"]) == ("wrong", "Wrong weight.", "Twill at 90 gsm.")
    assert held["cross_tenant_use"] is False
    assert twill.group == poplin.group, "two turns of a conversation are never split"


def test_A_CASE_NOBODY_COMPLETED_IS_REFUSED_BY_NAME(file: Path) -> None:
    write_cases([WRONG, RIGHT], file)
    with pytest.raises(GoldImportError) as refused:
        _load(file)
    assert WRONG.id in str(refused.value) and RIGHT.id in str(refused.value), "one judged right has no expected result either"
    _complete(file, **{"And twill?": {"Expected": "   "}, "Match poplin.": {"Expected": "Poplin."}})
    with pytest.raises(GoldImportError, match=WRONG.id):
        _load(file)
    _complete(file, **{"And twill?": None})
    assert [item.id for item in _load(file).items] == [RIGHT.id], "a case is left out by deleting its row"


def test_A_CHECK_THE_PRODUCT_DOES_NOT_HAVE_IS_REFUSED(file: Path) -> None:
    write_cases([WRONG], file)
    _complete(file, **{"And twill?": {"Check": "names_a_cloht"}})
    with pytest.raises(GoldImportError, match="names_a_cloht.*names_a_cloth"):
        _load(file, checks=["names_a_cloth"])


def test_A_CASE_KEEPS_ITS_ID_WHEN_IT_IS_EDITED_AND_WHEN_IT_FAILS_AGAIN(file: Path) -> None:
    write_cases([WRONG], file)
    _complete(file, **{"And twill?": {"Request": "And twill, please?", "Expected": "Twill at 120 gsm."}})
    (item,) = _load(file).items
    assert (item.id, item.input["request"]) == (WRONG.id, "And twill, please?")
    again = dataclasses.replace(WRONG, run_id="r9", request="and  TWILL?", answer="Another answer.", repeats=())
    assert again.id == WRONG.id
    for other in (dataclasses.replace(WRONG, scope=("mill", "aw26")), dataclasses.replace(WRONG, earlier=())):
        assert other.id != WRONG.id


def test_A_REVIEWERS_WORK_IS_NEVER_WRITTEN_OVER(file: Path) -> None:
    write_cases([WRONG], file)
    before = file.read_bytes()
    with pytest.raises(FileExistsError):
        write_cases([RIGHT], file)
    assert file.read_bytes() == before


def test_WRONG_IN_ONE_RUN_AND_RIGHT_IN_ANOTHER_IS_ONE_CASE_THE_WRONG_ONE(file: Path) -> None:
    right = dataclasses.replace(WRONG, run_id="r5", answer="Twill at 120 gsm.", verdict=RIGHT.verdict, repeats=())
    assert write_cases([right, WRONG], file) == 1
    _complete(file, **{"And twill?": {"Expected": "Twill at 120 gsm."}})
    (item,) = _load(file).items
    assert (item.metadata["judged"], item.metadata["runs"]) == ("wrong", ["r1", "r0", "r5"])


def test_TENANTS_ARE_MIXED_ONLY_WHEN_EVERY_CASE_ALLOWS_IT(file: Path, tmp_path: Path) -> None:
    other = dataclasses.replace(WRONG, scope=("another", "ss26"), cross_tenant_use=True)
    with pytest.raises(ValueError, match="several tenants"):
        write_cases([WRONG, other], file)
    assert not file.exists()
    write_cases([dataclasses.replace(WRONG, cross_tenant_use=True), other], file)
    _complete(file, **{"And twill?": {"Expected": "Twill."}})
    assert len(_load(file).items) == 2
    _complete(file, **{"And twill?": {"Cross-tenant use": ""}})
    with pytest.raises(GoldImportError, match="several tenants"):
        _load(file)


def test_TEXT_FROM_A_RUN_IS_NEVER_A_FORMULA(tmp_path: Path) -> None:
    file = tmp_path / "cases.xlsx"
    write_cases([dataclasses.replace(WRONG, request='=HYPERLINK("http://x","y")', answer="#N/A")], file)
    row = {name.value: cell for name, cell in zip(*openpyxl.load_workbook(file).active.iter_rows())}
    assert (row["Request"].value, row["Request"].data_type) == ('=HYPERLINK("http://x","y")', "s")
    assert (row["Answer"].value, row["Answer"].data_type) == ("#N/A", "s")


@pytest.mark.parametrize("text", ["é" * (LONGEST_CELL + 1), "\U0001f9f5" * (LONGEST_CELL // 2 + 1), "a\x07b"])
def test_TEXT_A_SPREADSHEET_WOULD_CUT_IS_REFUSED_AND_JSONL_HOLDS_IT(tmp_path: Path, text: str) -> None:
    turn = dataclasses.replace(WRONG, request=text)
    with pytest.raises(ValueError, match="Request.*jsonl"):
        write_cases([turn], tmp_path / "cases.xlsx")
    assert not (tmp_path / "cases.xlsx").exists()
    write_cases([turn], tmp_path / "cases.jsonl")
    assert json.loads((tmp_path / "cases.jsonl").read_text())["Request"] == text


@pytest.mark.parametrize("cells", [{"Earlier turns": "Match poplin."}, {"Questions": '[{"question": "Which mill?"}]'},
                                   {"All runs": "r1"}, {"Run": ""}, {"Scope": "[]"}, {"Turn": "second"}, {"Request": " "}])
def test_A_CASE_DAMAGED_IN_EDITING_IS_REFUSED_WITH_ITS_PLACE(file: Path, cells: dict[str, str]) -> None:
    write_cases([WRONG], file)
    _complete(file, **{"And twill?": {"Expected": "Twill.", **cells}})
    with pytest.raises(GoldImportError, match=r"cases\.\w+: .*\d+: "):
        _load(file)


def test_AN_UPLOAD_LOADS_AND_A_CSV_IS_NOT_WRITTEN(tmp_path: Path) -> None:
    file = tmp_path / "cases.jsonl"
    write_cases([WRONG], file)
    _complete(file, **{"And twill?": {"Expected": {"weight": 120}}})
    upload = IngestSource(data=file.read_bytes(), name="reviewed.jsonl")
    assert _load(upload).items[0].expected == {"weight": 120}, "in JSONL an expected result may be a record"
    for path, turns in ((tmp_path / "cases.csv", [WRONG]), (tmp_path / "none.jsonl", [])):
        with pytest.raises(ValueError):
            write_cases(turns, path)


def test_FROM_A_RECORDED_RUN_TO_A_GOLD_SET(file: Path, tmp_path: Path) -> None:
    from rag_wright.harness import FileTrajectories, judged_turns, record_verdict, register_trajectory_store
    from tests.harness.test_harness_judged import SCOPE, _answers, _ask

    register_trajectory_store(FileTrajectories(tmp_path / "runs"))
    try:
        door = _answers("Poplin.", "Twill at 90 gsm.")
        _ask(door)
        _ask(door, "And twill?")
        record_verdict(SCOPE, "r", RunVerdict(passed=False, by="a reviewer", why="Wrong weight."))
        write_cases(judged_turns(SCOPE), file)
    finally:
        register_trajectory_store(None)
    _complete(file, **{"And twill?": {"Expected": "Twill at 120 gsm."}})
    (item,) = _load(file).items
    assert (item.input["request"], item.input["earlier"]) == ("And twill?", [{"request": "Match poplin.", "answer": "Poplin."}])
    assert (item.metadata["scope"], item.metadata["turn"]) == (list(SCOPE), 2)
