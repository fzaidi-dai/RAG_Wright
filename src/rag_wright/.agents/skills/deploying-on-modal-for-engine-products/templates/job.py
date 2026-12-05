"""A job on Modal that runs to completion and exits: a list of items, each processed once by a worker (on a GPU of
your choice, or on CPU), its result kept on a Volume the moment it is done, X/N progress in a log on the same
Volume, and one result artifact at the end. A run that is killed is resumed by running it again with the same run
id: the items already done are skipped.

Template from the `deploying-on-modal-for-engine-products` skill (`resources/job.md` explains every choice).
Copy it into your repository (for example `deploy/modal_job.py`), set the product constants below, and run:

    modal token info                                   # the workspace you mean (skill, section 1)
    MODAL_IMAGE_BUILDER_VERSION=2025.06 GPU=L4 modal run --detach deploy/modal_job.py --run-id 2026-12-05-a
    modal volume get <VOLUME_NAME> runs/2026-12-05-a/progress.log -             # X/N while it runs
    modal volume get <VOLUME_NAME> runs/2026-12-05-a/result.json result.json    # the result, once it is done

`GPU` unset runs the workers on CPU. `APP_NAME`, `VOLUME_NAME`, `GPU`, `MAX_CONTAINERS` and `SECRET_NAME` come from
the environment, so a different run is a command, not an edit.
"""
from __future__ import annotations

import importlib
import json
import os
import posixpath
import re
import subprocess
import time
import tomllib
import uuid
from pathlib import Path

import modal

# --- The product: set these ----------------------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]      # the product repository, as seen from where this file sits
PACKAGE = "yourproduct"                          # the import name the build proves importable
ITEMS = "yourproduct.job:items"                  # "module:function" returning the item keys (file-name safe strings)
PROCESS = "yourproduct.job:process"              # "module:function" taking one key, returning a JSON-able result
PREPARE = ""                                     # optional "module:function" run ONCE before the fan-out (fetch the
                                                 # model weights into HF_HOME), so workers never download the same files

APP_NAME = os.environ.get("APP_NAME", "yourproduct-job")
VOLUME_NAME = os.environ.get("VOLUME_NAME", f"{APP_NAME}-data")
GPU = os.environ.get("GPU") or None              # "L4", "A10G", "A100-80GB", ... on the workers only; unset = CPU
MAX_CONTAINERS = int(os.environ.get("MAX_CONTAINERS", "9"))   # your account's cap minus one (`run` holds a slot)
SECRET_NAME = os.environ.get("SECRET_NAME", "")  # a named secret with the keys the work calls with, if any
SECRETS = [modal.Secret.from_name(SECRET_NAME)] if SECRET_NAME else []

MOUNT = "/data"                                  # the Volume, mounted ONCE
RUNS = f"{MOUNT}/runs"                           # runs/<run_id>/{items/<key>.json, progress.log, result.json}
ITEM_TIMEOUT = 3600                              # one item; Modal's default is 300 s
RUN_TIMEOUT = 24 * 3600                          # the whole run: the orchestrator waits for every item
COMMIT_EVERY = 15                                # seconds between commits of the progress log


def container_env() -> dict[str, str]:
    """The settings that differ in the container, applied in process so they win over the secret."""
    return {"HF_HOME": f"{MOUNT}/models", "HF_HUB_DISABLE_XET": "1"}


_METADATA = ("pyproject.toml", "README.md", "LICENSE")   # what a build backend reads besides the source


def _lock_path_dependencies() -> list[tuple[str, Path, str]]:
    """Each editable or directory dependency in `uv.lock` (the engine, in co-development): its name, its local
    checkout and the path the lock resolves it to inside the image, so the committed lock resolves verbatim.
    Assumes a `src/` layout, as the engine has."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    found = []
    for package in lock.get("package", []):
        source = package.get("source", {})
        rel = source.get("editable") or source.get("directory")
        if rel and rel != ".":
            found.append((package["name"], (ROOT / rel).resolve(),
                          posixpath.normpath(posixpath.join("/app", rel))))
    return found


def _with_metadata(image: modal.Image, src: Path, target: str) -> modal.Image:
    for name in _METADATA:
        if (src / name).exists():
            image = image.add_local_file(src / name, f"{target}/{name}", copy=True)
    return image


def _build_image() -> modal.Image:
    # the uv that wrote the lock, so the container reads it the same way
    uv_version = subprocess.run(["uv", "--version"], capture_output=True, text=True, check=True).stdout.split()[1]
    image = (
        modal.Image.from_registry(
            "ubuntu:24.04", add_python="3.12",
            setup_dockerfile_commands=["RUN ln -sf $(command -v python3) /usr/local/bin/python"])
        .entrypoint([])
        .apt_install("curl", "ca-certificates")
        .pip_install(f"uv=={uv_version}")   # only what the export reads, so a README edit costs no install
        .add_local_file(ROOT / "pyproject.toml", "/app/pyproject.toml", copy=True)
        .add_local_file(ROOT / "uv.lock", "/app/uv.lock", copy=True)
        .workdir("/app")
    )
    path_deps = _lock_path_dependencies()
    skip = " ".join(f"--no-emit-package {name}" for name, _, _ in path_deps)
    # Third-party dependencies first: the layer a code change in this product or a path dependency never touches.
    # On a GPU, PyPI's Linux torch wheel brings its own CUDA libraries; Modal provides the driver.
    image = image.run_commands(
        f"uv export --frozen --no-dev --no-emit-project --no-hashes {skip} -o /tmp/requirements.txt",
        "uv pip install --system -r /tmp/requirements.txt",
    )
    # --no-sources and one layer per path dependency: see `templates/web_app.py` (MD-3, measured).
    for _, src, target in path_deps:   # only what a build backend reads
        image = _with_metadata(image.add_local_dir(src / "src", f"{target}/src", copy=True), src, target)
        image = image.run_commands(f"uv pip install --system --no-deps --no-sources -e {target}")
    image = _with_metadata(image, ROOT, "/app").add_local_dir(ROOT / "src", "/app/src", copy=True)
    image = image.run_commands(
        "uv pip install --system --no-deps --no-sources -e /app",
        f'python -c "import {PACKAGE}; from typing_extensions import sentinel"',
    )
    return image.env({"APP_NAME": APP_NAME, "VOLUME_NAME": VOLUME_NAME, "GPU": GPU or "",
                      "MAX_CONTAINERS": str(MAX_CONTAINERS), "SECRET_NAME": SECRET_NAME})


image = _build_image() if modal.is_local() else modal.Image.debian_slim()   # a container never rebuilds it
app = modal.App(APP_NAME, image=image)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)


def _load(target: str):
    module, name = target.split(":")
    return getattr(importlib.import_module(module), name)


# --- The run's files on the Volume ---------------------------------------------------------------------------------
def _check_name(name: str) -> str:
    """A run id or item key becomes a file name: refuse one that could leave its directory."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError(f"{name!r} is not a safe file name (ASCII letters, digits, '_', '.', '-')")
    return name


def _item_path(run_id: str, key: str) -> str:
    return f"{RUNS}/{_check_name(run_id)}/items/{_check_name(key)}.json"


def _write_json(path: str, value) -> None:
    """Whole or not at all: a run killed mid-write leaves no half file that would count as done."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{uuid.uuid4().hex}.tmp"          # two attempts at one item never share a temporary file
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f)
    os.replace(tmp, path)


class _Progress:
    """X/N lines to `progress.log` on the Volume, committed at most every COMMIT_EVERY seconds so a reader of the
    Volume sees them while the run goes on."""

    def __init__(self, path: str, commit) -> None:
        self.path, self.commit, self.committed = path, commit, 0.0

    def __call__(self, line: str, *, final: bool = False) -> None:
        print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if final or time.monotonic() - self.committed >= COMMIT_EVERY:
            self.commit()
            self.committed = time.monotonic()


def _run(run_id: str, keys: list[str], map_items, commit) -> dict:
    """Skip the items already on the Volume, process the rest through `map_items` and write `result.json`. Outputs
    arrive as they finish: `{"key", "result"}` or `{"key", "error"}` from `work`, or an exception when a container
    died or timed out (no key: its item is named failed at the end). Returns the summary (no results)."""
    if len(set(keys)) != len(keys):
        raise ValueError("the item keys are not unique: two items would share one result file")
    paths = {key: _item_path(run_id, key) for key in keys}   # refuses an unsafe run id or key before any work
    run_dir = f"{RUNS}/{run_id}"
    os.makedirs(run_dir, exist_ok=True)
    started = time.monotonic()
    results = {}
    for key, path in paths.items():
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                results[key] = json.load(f)["result"]
    todo = [key for key in keys if key not in results]
    log = _Progress(f"{run_dir}/progress.log", commit)
    log(f"[start] {len(keys)} items: {len(results)} already done, {len(todo)} to run; "
        f"gpu={GPU or 'none'}, up to {MAX_CONTAINERS} containers")
    failed = {}
    for i, out in enumerate(map_items(todo), 1):
        if isinstance(out, BaseException):
            log(f"[job] {i}/{len(todo)} ? FAILED {out!r}")
        elif "error" in out:
            failed[out["key"]] = out["error"]
            log(f"[job] {i}/{len(todo)} {out['key']} FAILED {out['error']}")
        else:
            results[out["key"]] = out["result"]
            log(f"[job] {i}/{len(todo)} {out['key']} ok")
    for key in todo:
        if key not in results and key not in failed:
            failed[key] = "no output: its container died or timed out"
    summary = {"run_id": run_id, "items": len(keys), "done": len(results), "failed": failed,
               "seconds": round(time.monotonic() - started, 1)}
    _write_json(f"{run_dir}/result.json", {**summary, "results": results})
    log(f"[end] {len(results)}/{len(keys)} done, {len(failed)} failed, {summary['seconds']}s", final=True)
    return summary


# --- The functions -------------------------------------------------------------------------------------------------
@app.function(volumes={MOUNT: volume}, secrets=SECRETS, gpu=GPU, timeout=ITEM_TIMEOUT,
              max_containers=MAX_CONTAINERS)            # the fan-out, sized to the account's cap
def work(key: str, run_id: str) -> dict:
    """One item. Its result is on the Volume, committed, before it returns: a run killed after this keeps it."""
    os.environ.update(container_env())
    try:
        result = _load(PROCESS)(key)                    # cache a model per process in your code (functools.cache)
    except Exception as exc:                            # noqa: BLE001 -- recorded against its key, retried by a rerun
        return {"key": key, "error": repr(exc)}
    _write_json(_item_path(run_id, key), {"key": key, "result": result})
    volume.commit()
    return {"key": key, "result": result}


@app.function(volumes={MOUNT: volume}, secrets=SECRETS, timeout=RUN_TIMEOUT)   # no GPU: it only waits
def run(run_id: str) -> dict:
    os.environ.update(container_env())
    keys = list(_load(ITEMS)())
    if PREPARE:                                         # once, committed before any worker starts
        _load(PREPARE)()
        volume.commit()
    return _run(run_id, keys, lambda todo: work.map(todo, kwargs={"run_id": run_id}, order_outputs=False,
                                                    return_exceptions=True), volume.commit)


@app.local_entrypoint()
def main(run_id: str):
    """Triggers ONE function, the run: in detached mode Modal keeps only the last triggered function alive, and a
    `.spawn` here would be cancelled the moment this returns."""
    summary = run.remote(run_id)
    print(json.dumps(summary, indent=2))
    if summary["failed"]:
        raise SystemExit(1)
