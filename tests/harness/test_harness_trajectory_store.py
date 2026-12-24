"""AT-3a: what a run's record may hold, and where it goes (docs/specs/atif/plan.md)."""

from __future__ import annotations

import base64
import hashlib
import json
import stat
import uuid
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import (FileTrajectories, check_trajectory_store, register_trajectory_store, trajectories,
                                trajectory_store)
from tests.harness.fabric import FabricContext, _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_trajectories import _all, _files, _named, _root, _texts, _told

#: Planted in every place a run's text comes from. Built here, so that no scanner takes this file for a leak.
OPENROUTER = "sk-or-v1-" + "a1b2c3d4" * 8
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))


@pytest.fixture(autouse=True)
def _no_store_left_over() -> Any:
    yield
    register_trajectory_store(None)


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("RAG_TRAJECTORY_DIR", str(tmp_path / "runs"))
    return tmp_path / "runs"


def _record(context: Any, messages: list[Any], reply: Any, run_id: str = "one") -> Any:
    recorder = trajectories.recorder_for(context, run_id, agent="matcher")
    _told(recorder, messages, reply)
    return recorder


def _everything(folder: Path) -> str:
    return "\n".join(p.read_bytes().decode("latin-1") for p in folder.rglob("*") if p.is_file())


# --- tenants -------------------------------------------------------------------------------------------------------


def test_THE_FILE_STORE_KEEPS_THE_STORES_RULES(tmp_path: Path) -> None:
    check_trajectory_store(FileTrajectories(tmp_path))


def test_A_STORE_THAT_MIXES_TENANTS_FAILS_THE_CHECK(tmp_path: Path) -> None:
    class Mixed(FileTrajectories):
        def read(self, scope: tuple[str, ...], run_id: str) -> Any:
            return super().read((scope[0].lower(), *scope[1:]), run_id)

        def append(self, scope: tuple[str, ...], run_id: str, record: dict[str, Any]) -> None:
            super().append((scope[0].lower(), *scope[1:]), run_id, record)

    with pytest.raises(AssertionError):
        check_trajectory_store(Mixed(tmp_path))


@pytest.mark.parametrize(("one", "other"), [
    ((("Acme",), "r"), (("acme",), "r")),               # one folder, on a Mac's or a Windows disk
    ((("a",), "b"), (("a", "b"), "b")),                 # a run named as a narrower scope is
    ((("a", "b"), "blobs"), (("a", "b", "blobs"), "x")),
    ((("a", ".."), "r"), (("a",), "r")),
    ((("a/b",), "r"), (("a", "b"), "r")),
])
def test_NO_TWO_SCOPES_SHARE_A_FOLDER(tmp_path: Path, one: Any, other: Any) -> None:
    store = FileTrajectories(tmp_path)
    folders = [str(store.folder(*which)).lower() for which in (one, other)]

    assert folders[0] != folders[1] and all(Path(f).is_relative_to(str(tmp_path).lower()) for f in folders)
    assert not any(Path(a).is_relative_to(b) for a, b in (folders, folders[::-1])), "deleting one would take the other"


def test_DELETING_A_TENANT_TAKES_ALL_OF_ITS_RUNS_AND_NO_OTHERS(kept: Path) -> None:
    mine, other = _a_context(), FabricContext("another", "ss27", "resort")
    for context in (mine, other):
        _record(context, [HumanMessage("Match.", id="h")], AIMessage("Done.", id="a")).close("completed")

    store = FileTrajectories(kept)
    store.delete(mine.scope[:1])

    assert not list(store.read(mine.scope, "one")) and list(store.read(other.scope, "one"))
    with pytest.raises(ValueError, match="scope"):
        store.delete(())


@pytest.mark.parametrize(("said", "kept_as"), [(True, True), (False, False), (None, False), ("yes", False)])
def test_A_RECORD_SAYS_WHOSE_IT_IS_AND_WHETHER_IT_MAY_BE_USED_FOR_OTHERS(kept: Path, said: Any, kept_as: bool) -> None:
    class Context(FabricContext):
        cross_tenant_use = said

    context = Context("acme", "ss27", "resort")
    _record(context, [HumanMessage("Match.", id="h")], AIMessage("Done.", id="a")).close("completed")

    (segment,) = [r["extension"]["data"] for r in FileTrajectories(kept).read(context.scope, "one")
                  if r["type"] == "extension"]
    assert (segment["tenant"], segment["scope"], segment["cross_tenant_use"]) == (
        "acme", ["acme", "ss27", "resort"], kept_as)


def test_WITH_NOTHING_SAID_A_RECORD_IS_FOR_ITS_TENANT_ONLY(kept: Path) -> None:
    _record(_a_context(), [HumanMessage("Match.", id="h")], AIMessage("Done.", id="a")).close("completed")

    (segment,) = [json.loads(line) for line in _files(kept)[0].read_text().splitlines() if '"extension"' in line]
    assert segment["extension"]["data"]["cross_tenant_use"] is False


# --- secrets -------------------------------------------------------------------------------------------------------


def test_A_PLANTED_SECRET_REACHES_NO_FILE_WHEREVER_IT_WAS(kept: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from langchain_core.messages import SystemMessage

    own = 'pass"word/4 of+ours'
    monkeypatch.setenv("SOME_STORE_PASSWORD", own)
    system, asked = SystemMessage(f"Use {OPENROUTER}."), HumanMessage(f"My key is {OPENROUTER}", id="h")
    call = _call("read_it", {"api_key": "short-one", "query": f"x {own}", "at": {"deep": [OPENROUTER]}}, "c1")
    reply = AIMessage(f"Trying {own}", id="a", tool_calls=call.tool_calls)
    recorder = _record(_a_context(), [system, asked], reply)
    tool_run = uuid.uuid4()
    recorder.on_tool_start({"name": "read_it"}, "", run_id=tool_run, tool_call_id="c1",
                           metadata={"langgraph_checkpoint_ns": "tools:1"})
    long = ToolMessage(json.dumps({"password": "hunter-two", "own": own}) + "x" * 200_000 + OPENROUTER,
                       tool_call_id="c1", id="t")
    recorder.on_tool_end(long, run_id=tool_run)
    _told(recorder, [system, asked, reply, ToolMessage(f"shortened {OPENROUTER}", tool_call_id="c1", id="t")],
          AIMessage("Done.", id="b"))
    recorder.close("failed", error=RuntimeError(f"401 for {OPENROUTER} at https://bob:hunter-two@db.local/x"))

    everything = _everything(kept)
    for secret in (OPENROUTER, own, json.dumps(own)[1:-1], json.dumps(json.dumps(own)[1:-1])[1:-1], "short-one",
                   "hunter-two"):
        assert secret not in everything, secret
    run = _all(_files(kept)[0])
    assert _texts(_root(run)["steps"])[0] == ("user", "My key is [REDACTED]")
    assert _root(run)["trajectory"].agent.system_instructions == "Use [REDACTED]."
    assert sum("source" in line and '"system"' in line for line in _files(kept)[0].read_text().splitlines()) == 0, (
        "the same instructions, seen again, were taken for new ones")


@pytest.mark.parametrize("text", [
    "sk-proj-" + "Ab1_" * 12, "sk-ant-api03-" + "Ab1-" * 12, "ghp_" + "a1B2" * 9, "github_pat_" + "a1B2" * 10,
    "AKIA" + "ABCD1234" * 2, "AIza" + "a1B2-" * 7, "xoxb-" + "123456789012-abcdef", "hf_" + "aB3d" * 9,
    "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0In0." + "c2lnbmF0dXJlLXBhcnQ",
    "Authorization: Bearer " + "a1b2c3d4e5f6g7h8", "-----BEGIN RSA PRIVATE KEY-----\nMIIE\nabc\n-----END RSA PRIVATE KEY-----",
    "postgresql://user:s3cr3tpw@db/x", "CLIENT_SECRET=a1b2c3d4", "{'refresh_token': 'a1b2c3d4'}",
])
def test_THE_COMMON_KINDS_OF_SECRET_ARE_KNOWN(text: str) -> None:
    from rag_wright.harness.redaction import Redaction

    clean = Redaction()(f"before {text} after")
    assert "[REDACTED]" in clean and clean.startswith("before ") and clean.endswith(" after"), clean
    assert not any(part in clean for part in ("a1b2c3d4", "s3cr3tpw", "MIIE", "a1B2a1B2", "Ab1", "aB3d", "c2lnbm"))


@pytest.mark.parametrize("text", [
    "Password: please choose one", "a task-force of sk-illed people", "the token count was 1200",
    "https://example.com:8080/a@b", "mill-a and mill-b have 40 rolls at 120 gsm", '{"next_token": "abc", "key": "warp"}',
    "3f2504e0-4f89-11d3-9a0c-0305e82c3301",
])
def test_ORDINARY_TEXT_IS_LEFT_ALONE(text: str) -> None:
    from rag_wright.harness.redaction import Redaction

    assert Redaction()(text) == text


@pytest.mark.parametrize("piece", ["eyJa", "sk-", "bearer ", "a-b.c", "password ", '\\"', "a_", "x://", "-----BEGIN PRIVATE KEY-----",
                                   '"password": "', "hf_", "&sig"])
def test_NO_TEXT_CAN_HOLD_UP_A_RUN(piece: str) -> None:
    """A tool's reply is anybody's text. A pattern that starts again at each piece would take minutes on this."""
    import time

    from rag_wright.harness.redaction import Redaction

    clean, began = Redaction(), time.perf_counter()
    clean(piece * (1_000_000 // len(piece)))
    assert time.perf_counter() - began < 5


def test_A_PRODUCT_ADDS_ITS_OWN_KINDS_OF_SECRET(tmp_path: Path) -> None:
    register_trajectory_store(FileTrajectories(tmp_path), secret_patterns=(r"MILL-\d{6}",))
    _record(_a_context(), [HumanMessage("Account MILL-123456", id="h")], AIMessage("ok", id="a")).close("completed")

    assert "MILL-123456" not in _everything(tmp_path)


# --- images and long results ------------------------------------------------------------------------------------------


def test_AN_IMAGE_IS_KEPT_BESIDE_THE_RECORD_ONCE(kept: Path) -> None:
    encoded = base64.b64encode(PNG).decode()
    shown = [{"type": "text", "text": "This one?"},
             {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
             {"type": "file", "base64": encoded, "mime_type": "application/pdf"},
             {"type": "image", "url": "https://x.example/a.png?signature=abcdef123456"}]
    _record(_a_context(), [HumanMessage(shown, id="h")], AIMessage("Yes.", id="a")).close("completed")

    (path,) = _files(kept)
    _text, image, document, linked = _root(_all(path))["steps"][0].content
    digest = hashlib.sha256(PNG).hexdigest()
    assert (image.type, document.type, linked.type) == ("image", "document", "image")
    assert image.source.digest == f"urn:sha256:{digest}" and image.source.size_bytes == len(PNG)
    assert (path.parent / image.source.uri).read_bytes() == PNG and document.source.uri == image.source.uri
    assert stat.S_IMODE((path.parent / image.source.uri).stat().st_mode) == 0o600
    assert linked.source.uri == "https://x.example/a.png", "a signed link's query is a way in"
    assert encoded not in path.read_text()


def test_AN_IMAGE_THAT_CANNOT_BE_READ_DOES_NOT_END_THE_RECORD(kept: Path) -> None:
    broken = [{"type": "image", "base64": "not base64!", "mime_type": "image/png"}, {"type": "image", "file_id": "f1"}]
    _record(_a_context(), [HumanMessage(broken, id="h")], AIMessage("Yes.", id="a")).close("completed")

    assert [s.source for s in _root(_all(_files(kept)[0]))["steps"]] == ["user", "agent"]


def test_A_LONG_TEXT_IS_KEPT_WHOLE_BESIDE_ITS_BEGINNING(kept: Path) -> None:
    long = "é" * 3_000_000
    reply = AIMessage("", id="a", tool_calls=_call("save_it", {"text": long, "name": "n"}, "c1").tool_calls)
    recorder = _record(_a_context(), [HumanMessage("Save.", id="h")], reply)
    _told(recorder, [HumanMessage("Save.", id="h"), reply, ToolMessage(long, tool_call_id="c1", id="t")],
          AIMessage("Done.", id="b"))
    recorder.close("completed")

    (path,) = _files(kept)
    assert path.stat().st_size < 200_000
    (saved,) = _named(_all(path), "save_it")
    (output,) = saved.output
    assert long.startswith(output.text) and output.text
    whole = output.modified_fields["text"].truncation
    assert whole.original_bytes == len(long.encode()) and (path.parent / whole.blob.uri).read_text() == long
    arguments = saved.modified_fields["arguments"].truncation.blob
    assert json.loads((path.parent / arguments.uri).read_text()) == {"text": long, "name": "n"}
    assert saved.arguments["name"] == "n" and long.startswith(saved.arguments["text"])


# --- the store a product gives -----------------------------------------------------------------------------------------


class InADict:
    """A product's own store, as small as one can be."""

    def __init__(self) -> None:
        self.runs: dict[Any, list[dict[str, Any]]] = {}
        self.blobs: dict[Any, bytes] = {}

    def read(self, scope: tuple[str, ...], run_id: str) -> Any:
        return iter(list(self.runs.get((scope, run_id), ())))

    def append(self, scope: tuple[str, ...], run_id: str, record: dict[str, Any]) -> None:
        self.runs.setdefault((scope, run_id), []).append(json.loads(json.dumps(record)))

    def keep(self, scope: tuple[str, ...], run_id: str, digest: str, data: bytes) -> str:
        self.blobs[scope, run_id, digest] = data
        return f"blobs/sha256/{digest[:2]}/{digest}"

    def kept(self, scope: tuple[str, ...], run_id: str, digest: str) -> bytes:
        return self.blobs[scope, run_id, digest]

    def judged(self, scope, *, passed, limit):
        from rag_wright.trajectories import says_passed

        return [key for key, held in self.runs.items() if key[0][:len(scope)] == scope
                and any(says_passed(record) is passed for record in held)][:limit]

    def flush(self, scope: tuple[str, ...], run_id: str) -> None: ...

    def delete(self, scope: tuple[str, ...], run_id: str | None = None) -> None:
        for held in (self.runs, self.blobs):
            for key in [k for k in held if k[0][:len(scope)] == scope and (run_id is None or k[:2] == (scope, run_id))]:
                del held[key]


def test_A_PRODUCTS_OWN_STORE_IS_USED_AND_A_RUN_GOES_ON_IN_IT(kept: Path) -> None:
    store = InADict()
    check_trajectory_store(store)
    register_trajectory_store(store)
    asked, reply = HumanMessage("Match.", id="h"), AIMessage("Done.", id="a")
    _record(_a_context(), [asked], reply).close("completed")
    _record(_a_context(), [asked, reply, HumanMessage("And?", id="h2")], AIMessage("No.", id="b")).close("completed")

    (records,) = store.runs.values()
    steps = [r["event"]["step"]["content"][0]["text"] for r in records if "step" in r.get("event", {})]
    assert steps == ["Match.", "Done.", "And?", "No."] and not kept.exists(), "the product's store, and only it"


def test_A_STORE_THAT_FAILS_DOES_NOT_FAIL_THE_RUN() -> None:
    from rag_wright.harness import Route
    from tests.harness.test_harness_patterns import MODELS, _always, _ask, _door, _reports

    class Down(InADict):
        def append(self, *_: Any) -> None:
            raise ConnectionError("the database is down")

    register_trajectory_store(Down())
    run, _spent = _ask(_door(Route(MODELS, default="small", choose=_always("large")), _reports("poplin")))
    assert run.waiting_on is None and run.state["structured_response"].swatches == ["poplin"]


def test_A_PAUSED_RUN_IS_ANSWERED_AND_KEPT_WHOLE_IN_A_PRODUCTS_STORE(tmp_path: Path) -> None:
    """Through the real door: what a file holds and what a product's store holds are the same run."""
    import asyncio

    from rag_wright.harness import Route
    from tests.harness.test_harness_patterns import MODELS, NoOperations, _always, _door, _reports, ask_the_mill

    def talk() -> None:
        door = _door(Route(MODELS, default="small", choose=_always("large")),
                     _call("ask_the_mill", {"mill": f"Brightloom {OPENROUTER}"}, "q1"), _reports("poplin"),
                     tools=[ask_the_mill], surface=NoOperations())
        assert asyncio.run(door.ask(_a_context(), "Match.", run_id="one")).waiting_on is not None
        assert asyncio.run(door.answer(_a_context(), "one", "Yes.")).waiting_on is None

    def shape(records: Any) -> list[Any]:
        return [(r["type"], sorted(r.get("event", {})), (r.get("event", {}).get("step") or {}).get("source"))
                for r in records]

    own, files = InADict(), FileTrajectories(tmp_path)
    for store in (own, files):
        register_trajectory_store(store)
        talk()
    scope = _a_context().scope
    assert shape(own.read(scope, "one")) == shape(files.read(scope, "one")) != []
    assert OPENROUTER not in json.dumps(list(own.read(scope, "one"))) and _all(_files(tmp_path)[0])


def test_WHAT_IS_NOT_A_STORE_IS_REFUSED_WHEN_IT_IS_GIVEN() -> None:
    with pytest.raises(TypeError, match="TrajectoryStore"):
        register_trajectory_store(object())
    assert trajectory_store.trajectory_store_in_use() is None
