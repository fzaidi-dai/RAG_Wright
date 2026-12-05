"""MD-2: the deploy templates shipped with `deploying-on-modal-for-engine-products` keep the skill's rules, read from
their AST by the skill's own guard module, and each rule is proved to bite by planting it broken."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_TEMPLATES = (Path(__file__).resolve().parents[2] / "src" / "rag_wright" / ".agents" / "skills"
              / "deploying-on-modal-for-engine-products" / "templates")
_spec = importlib.util.spec_from_file_location("modal_guards", _TEMPLATES / "modal_guards.py")
guards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guards)

WEB_APP = (_TEMPLATES / "web_app.py").read_text(encoding="utf-8")


def test_the_web_app_template_keeps_every_rule():
    assert guards.violations(WEB_APP, stores_in_container=True) == []


# (what is planted, the text replaced, its replacement, the violation it must produce)
PLANTED = [
    ("an Alpine base", '"ubuntu:24.04"', '"alpine:3.20"', "Alpine"),
    ("an unpinned base", '"ubuntu:24.04"', '"ubuntu:latest"', "not pinned"),
    ("no python symlink", 'setup_dockerfile_commands=["RUN ln -sf $(command -v python3) /usr/local/bin/python"]',
     "setup_dockerfile_commands=[]", "python symlink"),
    ("the entrypoint kept", "        .entrypoint([])\n", "", "entrypoint"),
    ("a venv install", '"uv pip install --system -r /tmp/requirements.txt"', '"uv sync --frozen"', "uv sync"),
    ("an install outside the interpreter", '"uv pip install --system --no-deps --no-sources -e /app"',
     '"uv pip install --no-deps --no-sources -e /app"', "--system"),
    ("a build step after a run-time add", "image = image.add_local_dir(ROOT / FRONTEND_DIST, FRONTEND_REMOTE)",
     'image = image.add_local_dir(ROOT / FRONTEND_DIST, FRONTEND_REMOTE).run_commands("true")', "build step follows"),
    ("a Volume mounted twice", "volumes={MOUNT: volume}", 'volumes={MOUNT: volume, "/store": volume}',
     "more than one path"),
    ("one request at a time", "@modal.concurrent(max_inputs=100)", "", "@modal.concurrent"),
    ("two writers", "max_containers=1)", "max_containers=3)", "max_containers is not 1"),
    ("a snapshot of live stores", "max_containers=1)", "max_containers=1, enable_memory_snapshot=True)",
     "memory snapshot"),
    ("no stop registered", "    atexit.register(_stop_arcadedb, server)", "    pass", "no atexit stop"),
    ("a stop that stops nothing", "    server.terminate()\n", "", "stops nothing"),
    ("a stop that only says stop", "    server.terminate()\n", '    print("[stop] will stop now")\n', "stops nothing"),
    ("a chained install outside the interpreter", '"uv pip install --system --no-deps --no-sources -e /app"',
     '"uv pip install --system --no-deps --no-sources -e /app && uv pip install x"', "--system"),
    ("Image.uv_sync", ".workdir(\"/app\"))", ".workdir(\"/app\").uv_sync())", "uv_sync"),
    ("a process with no log", "stdout=log, stderr=log", "stdout=subprocess.DEVNULL, stderr=log", "discards"),
    ("a password constant", 'SECRET_NAME = f"{APP_NAME}-env"',
     'SECRET_NAME = f"{APP_NAME}-env"\nARCADEDB_PASSWORD = "dev-password"', "secret literal"),
    ("a password in a string", "rootPassword={password}", "rootPassword=dev123", "secret written"),
    ("a workspace URL", 'SECRET_NAME = f"{APP_NAME}-env"',
     'SECRET_NAME = f"{APP_NAME}-env"\nURL = "https://acme--yourproduct-web.modal.run"', "workspace URL"),
]


@pytest.mark.parametrize(("what", "old", "new", "expected"), PLANTED, ids=[p[0] for p in PLANTED])
def test_each_rule_bites_when_planted_broken(what, old, new, expected):
    assert WEB_APP.count(old) == 1, f"the template no longer holds the text the {what!r} plant replaces"
    found = guards.violations(WEB_APP.replace(old, new), stores_in_container=True)
    assert any(expected in v for v in found), f"{what}: no violation mentioning {expected!r} in {found}"


def test_with_a_managed_database_the_template_starts_nothing_and_keeps_every_other_rule():
    managed = WEB_APP.replace("WITH_ARCADEDB = True", "WITH_ARCADEDB = False")
    assert managed != WEB_APP
    assert guards.violations(managed) == []


def _serve_frontend_from_the_template(directory: Path):
    """Run the template's own `_serve_frontend` (read from its AST, so the template is not imported: importing it
    would build the image) against a directory standing in for the deployed front end."""
    import ast
    import os

    tree = ast.parse(WEB_APP)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_serve_frontend")
    namespace = {"os": os, "FRONTEND_REMOTE": str(directory)}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "web_app.py", "exec"), namespace)
    return namespace["_serve_frontend"]


def test_the_front_end_answers_deep_links_with_its_index_and_serves_only_its_own_files(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>the app</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("not served")
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"ok": True}

    _serve_frontend_from_the_template(dist)(app)
    client = TestClient(app)
    assert client.get("/api/health").json() == {"ok": True}          # the API wins
    assert client.get("/assets/app.js").text == "console.log(1)"     # a file is served
    assert "the app" in client.get("/cases/123").text                # a deep link gets the index
    assert "not served" not in client.get("/..%2Fsecret.txt").text   # nothing outside the directory
    assert "not served" not in client.get("/%2E%2E/secret.txt").text


# --- MD-4: the job template ----------------------------------------------------------------------------------------
JOB = (_TEMPLATES / "job.py").read_text(encoding="utf-8")


def test_the_job_template_keeps_every_rule():
    assert guards.violations(JOB) == []


JOB_PLANTED = [
    ("a fan-out not sized to the cap", ",\n              max_containers=MAX_CONTAINERS)", ")", "max_containers"),
    ("a worker on the default timeout", "gpu=GPU, timeout=ITEM_TIMEOUT,", "gpu=GPU,", "300 s"),
    ("a run on the default timeout", "secrets=SECRETS, timeout=RUN_TIMEOUT)", "secrets=SECRETS)", "300 s"),
    ("one call per item in a comprehension", "    summary = run.remote(run_id)\n",
     '    summary = [run.remote(f"{run_id}-{p}") for p in "ab"][-1]\n', "only the last"),
    ("a commit of something else", "    volume.commit()\n    return {", "    session.commit()\n    return {", "commit"),
    ("a run holding a GPU while it waits", "secrets=SECRETS, timeout=RUN_TIMEOUT)",
     "secrets=SECRETS, gpu=GPU, timeout=RUN_TIMEOUT)", "holds a GPU"),
    ("spawn and return", "    summary = run.remote(run_id)\n",
     '    run.spawn(run_id)\n    summary = {"failed": {}}\n', "spawn"),
    ("two functions from the entrypoint", "    summary = run.remote(run_id)\n",
     '    work.remote("warm-up", run_id)\n    summary = run.remote(run_id)\n', "only the last"),
    ("one call in a loop on your machine", "    summary = run.remote(run_id)\n",
     '    for part in ("a", "b"):\n        summary = run.remote(f"{run_id}-{part}")\n', "only the last"),
    ("a worker that never commits", "    volume.commit()\n    return {", "    return {", "commit"),
    ("the first failing item ends the run", "return_exceptions=True),", "),", "return_exceptions"),
    ("an install outside the interpreter", '"uv pip install --system --no-deps --no-sources -e /app"',
     '"uv pip install --no-deps --no-sources -e /app"', "--system"),
    ("a Volume mounted twice", "@app.function(volumes={MOUNT: volume}, secrets=SECRETS, gpu=GPU",
     '@app.function(volumes={MOUNT: volume, "/cache": volume}, secrets=SECRETS, gpu=GPU', "more than one path"),
    ("a secret literal", 'SECRET_NAME = os.environ.get("SECRET_NAME", "")',
     'SECRET_NAME = os.environ.get("SECRET_NAME", "")\nAPI_TOKEN = "sk-live-123"', "secret literal"),
]


@pytest.mark.parametrize(("what", "old", "new", "expected"), JOB_PLANTED, ids=[p[0] for p in JOB_PLANTED])
def test_each_job_rule_bites_when_planted_broken(what, old, new, expected):
    assert JOB.count(old) == 1, f"the job template no longer holds the text the {what!r} plant replaces"
    found = guards.violations(JOB.replace(old, new))
    assert any(expected in v for v in found), f"{what}: no violation mentioning {expected!r} in {found}"


def _definitions(source: str, names: set[str]) -> list:
    import ast

    return [n for n in ast.parse(source).body
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names
            or isinstance(n, ast.Assign) and any(getattr(t, "id", None) in names for t in n.targets)]


def test_the_two_templates_build_their_images_with_the_same_helpers():
    """Each template is copied alone into a product, so the image helpers are written twice: kept identical here."""
    import ast

    shared = {"_METADATA", "_lock_path_dependencies", "_with_metadata"}
    assert [ast.dump(n) for n in _definitions(JOB, shared)] == [ast.dump(n) for n in _definitions(WEB_APP, shared)]
    assert len(_definitions(JOB, shared)) == len(shared)


def _run_from_the_job_template(runs: Path):
    """The template's own `_run` and its helpers (read from its AST: importing it would build the image)."""
    import ast
    import json
    import os
    import re
    import time
    import uuid

    body = _definitions(JOB, {"_check_name", "_item_path", "_write_json", "_Progress", "_run"})
    namespace = {"os": os, "json": json, "re": re, "time": time, "uuid": uuid, "RUNS": str(runs), "GPU": None,
                 "MAX_CONTAINERS": 10, "COMMIT_EVERY": 0}
    exec(compile(ast.Module(body=body, type_ignores=[]), "job.py", "exec"), namespace)
    return namespace


def test_a_run_keeps_each_finished_item_and_a_rerun_does_only_what_is_left(tmp_path):
    t = _run_from_the_job_template(tmp_path)
    commits, given = [], []

    def worker(failing):
        def map_items(todo):   # stands in for work.map: each item's file written by its worker
            given.append(list(todo))
            for key in reversed(todo):                               # outputs arrive as they finish
                if key == failing.get("error"):
                    yield {"key": key, "error": "RuntimeError('broke')"}
                elif key == failing.get("died"):
                    yield TimeoutError("container timed out")         # Modal's exception carries no key
                else:
                    t["_write_json"](t["_item_path"]("r1", key), {"key": key, "result": key.upper()})
                    yield {"key": key, "result": key.upper()}
        return map_items

    first = t["_run"]("r1", ["a", "b", "c", "d"], worker({"error": "b", "died": "d"}), lambda: commits.append(1))
    assert first["done"] == 2 and first["failed"] == {"b": "RuntimeError('broke')",
                                                     "d": "no output: its container died or timed out"}
    result = json.loads((tmp_path / "r1" / "result.json").read_text())
    assert result["results"] == {"a": "A", "c": "C"}

    second = t["_run"]("r1", ["a", "b", "c", "d"], worker({}), lambda: commits.append(1))
    assert given[-1] == ["b", "d"]                             # only what was left
    assert second["done"] == 4 and second["failed"] == {}
    assert json.loads((tmp_path / "r1" / "result.json").read_text())["results"] == {
        "a": "A", "b": "B", "c": "C", "d": "D"}
    log = (tmp_path / "r1" / "progress.log").read_text()
    assert "b FAILED RuntimeError" in log and "? FAILED TimeoutError" in log
    assert "[job] 2/2 b ok" in log and "2 already done, 2 to run" in log
    assert commits                                              # the log reached the Volume


@pytest.mark.parametrize("keys", [["../escape"], ["a/b"], ["a", "a"], [".hidden"], ["caf\u00e9"]])
def test_a_key_that_is_not_a_safe_unique_file_name_is_refused(tmp_path, keys):
    t = _run_from_the_job_template(tmp_path)
    with pytest.raises(ValueError):
        t["_run"]("r1", keys, lambda todo: [], lambda: None)



# --- MD-6: the model server template -------------------------------------------------------------------------------
MODEL_SERVER = (_TEMPLATES / "model_server.py").read_text(encoding="utf-8")

MODEL_SERVER_PLANTED = [
    ("an unpinned vLLM image", '"vllm/vllm-openai:v0.34.0"', '"vllm/vllm-openai:latest"', "not pinned"),
    ("one request at a time", "@modal.concurrent(max_inputs=int(MAX_NUM_SEQS))\n", "", "@modal.concurrent"),
    ("an exit that stops nothing", "                proc.terminate()\n", "                pass\n", "stops nothing"),
    ("the entrypoint kept", "    .entrypoint([])", "    ", "entrypoint"),
    ("an unpinned annotated constant", 'VLLM_IMAGE = "vllm/vllm-openai:v0.34.0"', 'VLLM_IMAGE: str = "vllm/vllm-openai"',
     "not pinned"),
]


def test_the_model_server_template_keeps_every_rule():
    assert guards.violations(MODEL_SERVER) == []


@pytest.mark.parametrize(("what", "old", "new", "expected"), MODEL_SERVER_PLANTED,
                         ids=[p[0] for p in MODEL_SERVER_PLANTED])
def test_each_model_server_rule_bites_when_planted_broken(what, old, new, expected):
    assert MODEL_SERVER.count(old) == 1, f"the model server template no longer holds the text the {what!r} plant replaces"
    found = guards.violations(MODEL_SERVER.replace(old, new))
    assert any(expected in v for v in found), f"{what}: no violation mentioning {expected!r} in {found}"
