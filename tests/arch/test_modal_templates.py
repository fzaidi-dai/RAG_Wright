"""MD-2: the deploy templates shipped with `deploying-on-modal-for-engine-products` keep the skill's rules, read from
their AST by the skill's own guard module, and each rule is proved to bite by planting it broken."""
from __future__ import annotations

import importlib.util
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
