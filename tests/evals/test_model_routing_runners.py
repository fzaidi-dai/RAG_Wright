"""The model-routing benchmark runners (`eval/model_routing`): the spending limit holds, and each benchmark's own grader
tells a known-good answer from a known-bad one. The benchmark data is downloaded and not in git, so tests that need it
are skipped without it."""

from __future__ import annotations

import asyncio
import json
import multiprocessing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import atif
import httpx
import openai
import pytest
from langchain_core.messages import AIMessage

from eval.model_routing import bfcl, harbor_bench, judge, mtrag, sample, terminal
from eval.model_routing import run as campaigns
from eval.model_routing.ledger import Ledger, LimitReached, PayFirst
from eval.model_routing.terminal import scripted_model as _model
from eval.model_routing.worker import Row, Scope, Worker
from rag_wright.harness import FileTrajectories, register_trajectory_store, verdicts_on
from tests.harness.precedents import _call

CHEAP = "qwen4-35b"
needs_bfcl = pytest.mark.skipif(not bfcl.DATA.exists(), reason="BFCL is not downloaded")
needs_mtrag = pytest.mark.skipif(not mtrag.ROOT.exists(), reason="mtRAG is not downloaded")


def _report(answer: str = "", status: str = "done") -> AIMessage:
    return _call("Report", {"status": status, "answer": answer}, f"r{answer[:5]}{status}")


# --- the limit --------------------------------------------------------------------------------------------


def test_A_HOLD_THAT_COULD_PASS_THE_LIMIT_IS_REFUSED(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "l.db", 1.0)
    charge = ledger.hold("a", "m", 0.9)
    with pytest.raises(LimitReached):
        ledger.hold("a", "m", 0.2)
    ledger.settle(charge, 0.1)  # the real cost frees the rest
    ledger.hold("b", "m", 0.2)
    assert (round(ledger.spent(), 6), round(ledger.unsettled(), 6), ledger.spent("a")) == (0.3, 0.2, 0.1)


def _take(path: Path) -> int:
    taken = 0
    for _ in range(20):
        try:
            Ledger(path).hold("p", "m", 0.1)
            taken += 1
        except LimitReached:
            pass
    return taken


def test_PROCESSES_TOGETHER_NEVER_PASS_THE_LIMIT(tmp_path: Path) -> None:
    Ledger(tmp_path / "l.db", 2.05)
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        taken = pool.map(_take, [tmp_path / "l.db"] * 4)
    assert sum(taken) == 20


def test_THE_LIMIT_CANNOT_BE_CHANGED_LATER(tmp_path: Path) -> None:
    Ledger(tmp_path / "l.db", 3.0)
    assert Ledger(tmp_path / "l.db").limit_usd == 3.0
    with pytest.raises(ValueError, match="limit is"):
        Ledger(tmp_path / "l.db", 5.0)


def _started(guard: PayFirst, run_id: str, **asked: Any) -> None:
    guard.on_chat_model_start({}, [[AIMessage(content="x" * 2500)]], run_id=run_id, invocation_params=asked)


def test_A_CALL_IS_SETTLED_AT_ITS_REAL_COST_AND_HELD_WHEN_IT_IS_UNKNOWN(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "l.db", 1.0)
    guard = PayFirst(ledger, "r", CHEAP)
    said = SimpleNamespace(llm_output={"token_usage": {"cost": 0.0001}}, generations=[])
    _started(guard, "paid", max_tokens=8000)
    held = ledger.spent()
    assert held > 8000 * 0.36 / 1e6
    guard.on_llm_end(said, run_id="paid")
    assert ledger.spent() == 0.0001

    _started(guard, "timed-out", max_tokens=8000)
    guard.on_llm_error(TimeoutError(), run_id="timed-out")  # it may have been billed
    _started(guard, "no-cost", max_tokens=8000)
    guard.on_llm_end(SimpleNamespace(llm_output={}, generations=[]), run_id="no-cost")
    assert ledger.unsettled() == pytest.approx(2 * held)

    _started(guard, "refused", max_tokens=8000)
    refusal = openai.RateLimitError("busy", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    guard.on_llm_error(refusal, run_id="refused")
    assert ledger.unsettled() == pytest.approx(2 * held)


def test_A_CALL_WHOSE_COST_HAS_NO_BOUND_IS_NOT_SENT(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "l.db", 1.0)
    with pytest.raises(ValueError, match="no output limit"):
        _started(PayFirst(ledger, "r", CHEAP), "a")
    with pytest.raises(ValueError, match="no price"):
        _started(PayFirst(ledger, "r", "deepseek-flash"), "a", max_tokens=10)


def _ask(row: Row, ledger: Ledger, model: Any, **more: Any) -> Any:
    return asyncio.run(Worker(row, ledger, prompt="Answer.", model=model, **more).ask("What?"))


def test_A_WORKER_THE_LIMIT_STOPS_IS_NOT_FAILED(tmp_path: Path) -> None:
    row, model = Row("b", "t", CHEAP, 0), _model(_report("yes"))
    assert _ask(row, Ledger(tmp_path / "l.db", 0.000001), model) is None
    assert row.broke and "LimitReached" in row.outcome
    row.failed()
    assert row.passed is None
    assert next(model.messages).tool_calls  # the call was never sent


def test_A_RUN_THAT_SPENT_ITS_OWN_LIMIT_FAILS_AND_THE_CAMPAIGN_GOES_ON(tmp_path: Path) -> None:
    ledger, row = Ledger(tmp_path / "l.db", 1.0), Row("b", "t", CHEAP, 0)
    ledger.settle(ledger.hold(row.run, CHEAP, 0.02), 0.01)
    assert _ask(row, ledger, _model(_report("late")), run_limit_usd=0.01) is None
    assert row.outcome.startswith("stopped: ") and not row.broke
    assert _ask(Row("b", "t2", CHEAP, 0), ledger, _model(_report("yes")), run_limit_usd=0.01).answer == "yes"


def test_MONEY_SET_ASIDE_FOR_A_LOST_CALL_DOES_NOT_END_ITS_RUN(tmp_path: Path) -> None:
    ledger, row = Ledger(tmp_path / "l.db", 1.0), Row("b", "t", CHEAP, 0)
    ledger.hold(row.run, CHEAP, 0.3)  # it timed out, so its cost is not known
    assert _ask(row, ledger, _model(_report("yes")), run_limit_usd=0.1).answer == "yes"
    assert ledger.spent() > 0.3


def test_A_LOST_CONNECTION_DOES_NOT_LOSE_THE_RUN(tmp_path: Path) -> None:
    def replies() -> Any:
        raise openai.APIConnectionError(request=httpx.Request("POST", "http://x"))
        yield

    model = _model(_report("yes"))
    good, lost = model.messages, [replies()]

    class Flaky:
        def __iter__(self) -> Any:
            return self

        def __next__(self) -> Any:
            return next(lost.pop()) if lost else next(good)

    model.messages = Flaky()
    row = Row("b", "t", CHEAP, 0)
    assert _ask(row, Ledger(tmp_path / "l.db", 1.0), model).answer == "yes" and not lost


def test_A_REPLY_CUT_AT_THE_OUTPUT_LIMIT_IS_NAMED(tmp_path: Path) -> None:
    cut = [AIMessage(content="", response_metadata={"finish_reason": "length"}, id=f"cut{n}") for n in range(4)]
    row = Row("b", "t", CHEAP, 0)
    assert _ask(row, Ledger(tmp_path / "l.db", 1.0), _model(*cut)) is None
    assert "output limit" in row.outcome


def test_AN_EQUAL_CALL_RUNS_AGAIN(tmp_path: Path) -> None:
    """What a tool reads changes between two equal calls: reading a file again after an edit is not a repeat."""
    from langchain_core.tools import tool

    ran = []

    @tool
    def look() -> str:
        """Look."""
        ran.append(1)
        return f"look {len(ran)}"

    model = _model(_call("look", {}, "1"), _call("look", {}, "2"), _report("x"))
    _ask(Row("b", "t", CHEAP, 0), Ledger(tmp_path / "l.db", 1.0), model, tools=[look])
    assert len(ran) == 2


# --- BFCL -------------------------------------------------------------------------------------------------


@needs_bfcl
@pytest.mark.parametrize("task", [f"multi_turn_{kind}_{n}" for kind in bfcl.KINDS for n in (0, 57, 120)])
def test_BFCLS_CHECKER_PASSES_THE_REFERENCE_AND_FAILS_A_MISSING_TURN(task: str) -> None:
    truth = bfcl.tasks()[task]["truth"]
    right = [[[call] for call in turn] for turn in truth]
    assert bfcl.grade(task, right, f"good-{task}") == (True, "")
    last = max(n for n, turn in enumerate(truth) if turn)
    assert not bfcl.grade(task, [*right[:last], [], *right[last + 1:]], f"bad-{task}")[0]


@needs_bfcl
def test_A_RUN_ID_THAT_STARTS_WITH_A_DIGIT_IS_GRADED_LIKE_ANY_OTHER() -> None:
    """The benchmark evaluates a variable named after the run. Such a name is not valid Python, so every call failed on
    both sides, the two states were equal, and doing nothing useful passed (found in the pilot)."""
    task = "multi_turn_base_163"
    looked = [["get_flight_cost(travel_from='SFO', travel_to='LAX', travel_date='2026-11-16', travel_class='business')"]]
    assert not bfcl.grade(task, [looked, looked], "5468bd37")[0]

    talk = bfcl.Conversation(bfcl.tasks()[task], "5468bd37")
    airports = next(t for t in talk.tools() if t.name == "user_list_all_airports")
    assert "SFO" in asyncio.run(airports.ainvoke({}))


@needs_bfcl
def test_A_BFCL_CONVERSATION_RUNS_THROUGH_THE_HARNESS(tmp_path: Path) -> None:
    said = [_call("user_cd", {"folder": "document"}, "1"), _call("user_mkdir", {"dir_name": "temp"}, "2"),
            _call("user_mv", {"source": "final_report.pdf", "destination": "temp"}, "3"), _report("a"),
            _call("user_cd", {"folder": "temp"}, "4"),
            _call("user_grep", {"file_name": "final_report.pdf", "pattern": "budget analysis"}, "5"), _report("b"),
            _call("user_sort", {"file_name": "final_report.pdf"}, "6"), _report("c"),
            _call("user_cd", {"folder": ".."}, "7"),
            _call("user_mv", {"source": "previous_report.pdf", "destination": "temp"}, "8"),
            _call("user_cd", {"folder": "temp"}, "9"),
            _call("user_diff", {"file_name1": "final_report.pdf", "file_name2": "previous_report.pdf"}, "10"), _report("d")]
    row = asyncio.run(bfcl.run(Row("bfcl", "multi_turn_base_0", CHEAP, 0, run="0a"), Ledger(tmp_path / "l.db", 1.0),
                               model=_model(*said)))
    assert (row.passed, row.outcome, row.detail["why"]) == (True, "done", "")
    assert [len(turn) for turn in row.detail["made"]] == [3, 2, 1, 4]


@needs_bfcl
def test_A_FUNCTION_HELD_BACK_IS_OFFERED_ONLY_FROM_ITS_TURN() -> None:
    task = bfcl.tasks()["multi_turn_miss_func_0"]
    (turn, names), = task["missed_function"].items()
    talk = bfcl.Conversation(task, "r")
    held = {bfcl.PREFIX + name for name in names}
    assert not held & {t.name for t in talk.tools()}
    talk.turn = int(turn)
    assert held <= {t.name for t in talk.tools()} and "more functions" in talk.says()


# --- mtRAG and its judge -----------------------------------------------------------------------------------


@needs_mtrag
def test_MTRAGS_SCORE_REWARDS_DECLINING_ONLY_WHEN_THERE_IS_NO_ANSWER() -> None:
    def one(kind: str) -> str:
        return next(name for name, t in mtrag.tasks().items() if t["Answerability"] == [kind])

    assert mtrag.score(one("ANSWERABLE"), "Good. Rating: [[9]]", "no") == 0.9
    assert mtrag.score(one("ANSWERABLE"), "Rating: [[9]]", "Yes") == 0.0
    assert mtrag.score(one("UNANSWERABLE"), "Rating: [[2]]", "yes") == 1.0
    assert mtrag.score(one("UNANSWERABLE"), "Rating: [[9]]", "no") == 0.0


class _Batches:
    """OpenRouter's batch endpoint: accepts one, is unfinished once, fails once, then answers all but `silent`."""

    def __init__(self, answers: Any, silent: str = "") -> None:
        self.answers, self.silent, self.sent, self.polls = answers, silent, [], 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            self.sent.append(json.loads(request.content))
            return httpx.Response(202, json={"id": "batch_1", "status": "validating"})
        self.polls += 1
        if self.polls == 1:
            return httpx.Response(200, json={"id": "batch_1", "status": "in_progress"})
        if self.polls == 2:
            return httpx.Response(503)
        results = [{"custom_id": q["custom_id"], "response": None if q["custom_id"] == self.silent else {
            "body": {"choices": [{"message": {"content": self.answers(q["custom_id"])}}]}}} for q in self.sent[0]["requests"]]
        return httpx.Response(200, json={"id": "batch_1", "status": "completed", "usage": {"cost": 0.002},
                                         "results": results})


@needs_mtrag
def test_ANSWERS_ARE_JUDGED_IN_ONE_BATCH_PAID_ONCE(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    task = next(name for name, t in mtrag.tasks().items() if t["Answerability"] == ["ANSWERABLE"])
    rows = [Row("mtrag", task, CHEAP, n, run=f"r{n}", detail={"answer": "An answer."}) for n in range(3)]
    server = _Batches(lambda name: "Rating: [[8]]" if name == "r0-quality" else "Rating: [[3]]" if "quality" in name else "no",
                      silent="r2-idk")
    ledger, kept = Ledger(tmp_path / "l.db", 1.0), tmp_path / "judge.json"
    waiting = {"every_s": 0, "transport": httpx.MockTransport(server)}

    with pytest.raises(TimeoutError):
        asyncio.run(mtrag.grade(rows, ledger, kept, wait_s=-1, **waiting))
    held = ledger.unsettled()
    late = Row("mtrag", task, CHEAP, 3, run="r3", detail={"answer": "After the batch was sent."})
    asyncio.run(mtrag.grade([*rows, late], ledger, kept, **waiting))

    assert late.passed is None
    assert len(server.sent) == 1 and list(server.sent[0])[-1] == "requests"
    assert [row.passed for row in rows] == [True, False, None]
    assert held > 0.002 and ledger.spent() == 0.002


def test_A_REFUSED_BATCH_COSTS_NOTHING(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    ledger = Ledger(tmp_path / "l.db", 1.0)
    refuse = httpx.MockTransport(lambda request: httpx.Response(402, text="no credit"))
    with pytest.raises(RuntimeError, match="no credit"):
        asyncio.run(judge.ask({"a": "?"}, ledger, tmp_path / "j.json", transport=refuse))
    assert ledger.spent() == 0 and not (tmp_path / "j.json").exists()


# --- the Harbor benchmarks ----------------------------------------------------------------------------------


def test_THE_WORKER_REACHES_THE_CONTAINER_THROUGH_ITS_PARENT(tmp_path: Path) -> None:
    Ledger(tmp_path / "l.db", 1.0)
    sent: list[dict] = []

    async def go() -> Row:
        replies: asyncio.Queue = asyncio.Queue()

        def write(asked: dict) -> None:
            sent.append(asked)
            replies.put_nowait(json.dumps({"id": asked["id"], "stdout": "x" * 50_000, "stderr": "", "code": 3}))

        container = terminal.Container(replies.get, write)
        listening = asyncio.create_task(container.listen())
        shown = await container.run("cat big", 5)
        assert len(shown) < 13_000 and shown.endswith("[exit code 3]")
        asked = {"row": Row("terminal", "t", CHEAP, 0).record(), "ledger": str(tmp_path / "l.db"), "instruction": "Do it."}
        row = await terminal.do(asked, container, model=_model(
            _call("terminal", {"command": "ls", "timeout_s": 9999}, "1"), _report("did it")))
        listening.cancel()
        return row

    row = asyncio.run(go())
    assert (row.outcome, row.detail["report"]) == ("done", "did it")
    assert [(s["command"], s["timeout_s"]) for s in sent] == [("cat big", 5), ("ls", 600)]


def _trial(folder: Path, row: Row | None, **result: Any) -> Row:
    agent = folder / "task__x" / "agent"
    agent.mkdir(parents=True, exist_ok=True)
    (agent.parent / "result.json").write_text(json.dumps(result))
    if row is not None:
        (agent / "row.json").write_text(json.dumps(row.record()))
    return harbor_bench.read(Row("terminal", "t", CHEAP, 0, run="r"), folder)


def test_HARBORS_VERDICT_IS_READ_AND_NO_VERDICT_IS_NOT_A_FAILURE(tmp_path: Path) -> None:
    worked = Row("terminal", "t", CHEAP, 0, run="r", outcome="done", calls=4, usd=0.01)
    right, wrong = {"verifier_result": {"rewards": {"reward": 1.0}}}, {"verifier_result": {"rewards": {"reward": 0.0}}}
    late = wrong | {"exception_info": {"exception_type": "AgentTimeoutError", "exception_message": ""}}
    lost = {"exception_info": {"exception_type": "ConflictError", "exception_message": "no container"}}

    row = _trial(tmp_path / "a", worked, **right)
    assert (row.passed, row.calls, row.usd) == (True, 4, 0.01)
    assert _trial(tmp_path / "b", worked, **wrong).passed is False
    assert (_trial(tmp_path / "c", worked, **late).passed, _trial(tmp_path / "d", None, **late).broke) == (False, False)
    assert _trial(tmp_path / "e", None, **lost).broke
    assert _trial(tmp_path / "f", worked).broke  # the grader gave none
    refused = Row("terminal", "t", CHEAP, 0, run="r", outcome="error: LimitReached: no money")
    assert _trial(tmp_path / "g", refused, **wrong).passed is None
    assert harbor_bench.read(Row("terminal", "t", CHEAP, 0), tmp_path / "nothing").broke


def test_A_TRIAL_KEEPS_WHAT_ITS_WORKER_DID_WITH_THE_GRADERS_VERDICT(tmp_path: Path) -> None:
    """The worker's own record in the trial's folder, and the copy Harbor's tools read."""
    scope, agent = Scope("terminal").scope, tmp_path / "job" / "task__x" / "agent"
    row = Row("terminal", "t", CHEAP, 0, run="r")
    store = FileTrajectories(agent / "trajectories")

    async def go() -> Row:
        async def ran(command: str, timeout_s: int) -> str:
            return "hello.txt"

        return await terminal.do({"row": row.record(), "ledger": str(Ledger(tmp_path / "l.db", 1.0).path), "instruction": "Go."},
                                 SimpleNamespace(run=ran),
                                 model=_model(_call("terminal", {"command": "ls"}, "1"), _report("did it")))

    register_trajectory_store(store)
    try:
        done = asyncio.run(go())
    finally:
        register_trajectory_store(None)
    graded = _trial(tmp_path / "job", done, verifier_result={"rewards": {"reward": 0.0}})

    (verdict,) = verdicts_on(scope, graded.run, store=store)
    assert graded.passed is False and (verdict.passed, verdict.score) == (False, 0.0)
    copy = atif.v1.Trajectory.model_validate_json((agent / "trajectory.json").read_text())
    assert copy.schema_version == "ATIF-v1.8"
    assert [c.arguments for s in copy.steps for c in s.tool_calls or [] if c.function_name == "terminal"] == [{"command": "ls"}]


def test_A_RECORD_THAT_CANNOT_BE_READ_DOES_NOT_COST_THE_RUN(tmp_path: Path) -> None:
    store = FileTrajectories(tmp_path / "job" / "task__x" / "agent" / "trajectories")
    path = store.folder(Scope("terminal").scope, "r") / "events.atif-e.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("not a record\n")
    row = _trial(tmp_path / "job", Row("terminal", "t", CHEAP, 0, run="r", outcome="done"),
                 verifier_result={"rewards": {"reward": 1.0}})
    assert row.passed is True and row.detail["record"]


def test_A_CONTAINERS_MONEY_IS_THE_CAMPAIGNS_AND_NOT_THE_RUNS(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger, during = Ledger(tmp_path / "l.db", 1.0), {}
    said = {"agent": {"timeout_sec": 900}, "verifier": {"timeout_sec": 900}, "environment": {"cpus": 1, "memory_mb": 2048}}
    monkeypatch.setattr(harbor_bench, "_tasks", lambda folder: {"t": said})

    async def harbor(*command: str, **more: Any) -> Any:
        during.update(all=ledger.spent(), run=ledger.spent("r"))

        async def communicate() -> tuple[bytes, None]:
            return b"", None

        return SimpleNamespace(communicate=communicate)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", harbor)
    row = Row("terminal", "t", CHEAP, 0, run="r")
    row = asyncio.run(harbor_bench.run(row, ledger, harbor_bench.TERMINAL, tmp_path))
    assert during["all"] > 0.1 and during["run"] == 0
    assert ledger.spent() < 0.001  # settled at the time it took

    ledger.settle(ledger.hold("r", CHEAP, 0.02), 0.01)  # its worker was stopped before it could say what it spent
    row = asyncio.run(harbor_bench.run(row, ledger, harbor_bench.TERMINAL, tmp_path))
    assert (row.calls, row.usd) == (1, 0.01)


# --- the campaign -------------------------------------------------------------------------------------------


def _campaign(tmp_path: Path, limit: float = 1.0) -> Any:
    return campaigns.Campaign("c", limit, root=tmp_path)


def test_A_CAMPAIGN_DOES_ONLY_WHAT_IS_MISSING(tmp_path: Path) -> None:
    rows, seen = [Row("bfcl", f"t{n}", CHEAP, 0) for n in range(4)], []

    async def do(row: Row, campaign: Any, run_limit_usd: Any) -> Row:
        seen.append(row.task)
        if row.task == "t2" and seen.count("t2") == 1:
            raise RuntimeError("lost")
        row.passed, row.outcome = True, "done"
        return row

    campaign = _campaign(tmp_path)
    asyncio.run(campaigns.run(campaign, campaign.missing(rows[:3]), None, do))
    again = [Row("bfcl", f"t{n}", CHEAP, 0) for n in range(4)]
    asyncio.run(campaigns.run(campaign, campaign.missing(again), None, do))
    assert sorted(seen) == ["t0", "t1", "t2", "t2", "t3"]
    assert all(row.passed for row in campaign.rows()) and "| 4 | 4 | 0 | 0 |" in campaigns.report(campaign)


def test_NOTHING_STARTS_AFTER_THE_LIMIT_REFUSED(tmp_path: Path) -> None:
    campaign, started = _campaign(tmp_path, 0.05), []

    async def do(row: Row, campaign: Any, run_limit_usd: Any) -> Row:
        started.append(row.task)
        campaign.ledger.settle(campaign.ledger.hold(row.run, "m", 0.02), 0.02)
        row.passed = True
        return row

    asyncio.run(campaigns.run(campaign, [Row("sheets", f"t{n}", CHEAP, 0) for n in range(20)], None, do))
    assert campaign.ledger.spent() <= 0.05 and len(campaign.rows()) == 2 and len(started) <= 5


def test_THE_SAMPLES_HALVES_SHARE_NO_SOURCE() -> None:
    source = {"bfcl": bfcl.source, "mtrag": mtrag.source, "terminal": harbor_bench.source, "sheets": harbor_bench.source}
    drawn = sample.load()
    assert {b: [len(h) for h in halves.values()] for b, halves in drawn.items()} == {
        "bfcl": [40, 40], "mtrag": [40, 40], "terminal": [25, 25], "sheets": [25, 25]}
    for bench, halves in drawn.items():
        tuning, held_out = ({source[bench](task) for task in half} for half in halves.values())
        assert not tuning & held_out
