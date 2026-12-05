"""A product's web app on Modal: its FastAPI app, its built front end and (optionally) ArcadeDB, in ONE container.

Template from the `deploying-on-modal-for-engine-products` skill (`resources/web-app.md` explains every choice).
Copy it into your product repository (for example `deploy/modal_app.py`), set the four product constants below,
and deploy:

    modal token info                                        # the workspace you mean (skill, section 1)
    modal secret create <APP_NAME>-env --from-dotenv <file>  # the CONTAINER's settings only, never your laptop .env
    MODAL_IMAGE_BUILDER_VERSION=2025.06 modal deploy deploy/modal_app.py
    modal app stop <APP_NAME>                               # stops the compute; the Volume is kept

`APP_NAME` and `VOLUME_NAME` come from the environment so a staging app is a deploy, not an edit.
A product on managed databases sets `WITH_ARCADEDB = False`: no JRE, no ArcadeDB, nothing started.
"""
from __future__ import annotations

import atexit
import importlib
import os
import posixpath
import subprocess
import time
import tomllib
from pathlib import Path

import modal

# --- The product: set these four -----------------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]      # the product repository, as seen from where this file sits
PACKAGE = "yourproduct"                          # the import name the build proves importable
APP_FACTORY = "yourproduct.api:create_app"       # "module:function" returning the FastAPI app
FRONTEND_DIST = "web/dist"                       # the built front end, relative to ROOT ("" if none)
WITH_ARCADEDB = True                             # False with a managed database: the STORES parts are then skipped

APP_NAME = os.environ.get("APP_NAME", "yourproduct")
VOLUME_NAME = os.environ.get("VOLUME_NAME", f"{APP_NAME}-data")
MIN_CONTAINERS = int(os.environ.get("MIN_CONTAINERS", "0"))   # 1 keeps one warm (and billing) across deploys
SECRET_NAME = f"{APP_NAME}-env"

MOUNT = "/data"                                  # the Volume, mounted ONCE; every store's data lives under it
FRONTEND_REMOTE = "/app/frontend"

# --- STORES (delete this section with a managed database) ----------------------------------------------------------
ARCADEDB_VERSION = "26.11.1"                     # the version the engine is tested on; never latest
ARCADEDB_HOME = "/opt/arcadedb"
ARCADEDB_ARCHIVE = ("https://repo1.maven.org/maven2/com/arcadedb/arcadedb-package/"
                    f"{ARCADEDB_VERSION}/arcadedb-package-{ARCADEDB_VERSION}.tar.gz")
ARCADEDB_DATA = f"{MOUNT}/arcadedb/databases"
ARCADEDB_HEAP = "-Xms1G -Xmx2G"                  # Modal's cpu/memory are requests: an unbounded JVM sizes to the host


def container_env() -> dict[str, str]:
    """The settings that differ in the container, applied in process so they win over the secret."""
    env = {"HF_HOME": f"{MOUNT}/models", "HF_HUB_DISABLE_XET": "1"}
    if WITH_ARCADEDB:
        env |= {"ARCADEDB_HOST": "127.0.0.1", "ARCADEDB_PORT": "2480", "ARCADEDB_USER": "root",
                "ARCADEDB_PROTOCOL": "http"}
    return env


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
    )
    if WITH_ARCADEDB:
        image = image.apt_install("default-jre-headless").run_commands(
            f"mkdir -p {ARCADEDB_HOME}",
            f"curl -fsSL {ARCADEDB_ARCHIVE} -o /tmp/arcadedb.tar.gz",
            f"tar xzf /tmp/arcadedb.tar.gz -C {ARCADEDB_HOME} --strip-components=1",
            "rm /tmp/arcadedb.tar.gz",
            f"test -x {ARCADEDB_HOME}/bin/server.sh",
        )
    image = (image.pip_install(f"uv=={uv_version}")   # only what the export reads, so a README edit costs no install
             .add_local_file(ROOT / "pyproject.toml", "/app/pyproject.toml", copy=True)
             .add_local_file(ROOT / "uv.lock", "/app/uv.lock", copy=True)
             .workdir("/app"))
    path_deps = _lock_path_dependencies()
    skip = " ".join(f"--no-emit-package {name}" for name, _, _ in path_deps)
    # Third-party dependencies first: the layer a code change in this product or a path dependency never touches.
    image = image.run_commands(
        f"uv export --frozen --no-dev --no-emit-project --no-hashes {skip} -o /tmp/requirements.txt",
        "uv pip install --system -r /tmp/requirements.txt",
    )
    # --no-sources: each package is installed on its own, so its [tool.uv.sources] are not needed, and uv refuses
    # a relative source path that climbs above `/` in the image even with --no-deps (MD-3, measured).
    # Each path dependency is installed in its own layer BEFORE this product's source, so a product code change
    # does not re-run it (MD-3: in one shared layer a code-only deploy took 104 s).
    for _, src, target in path_deps:   # only what a build backend reads
        image = _with_metadata(image.add_local_dir(src / "src", f"{target}/src", copy=True), src, target)
        image = image.run_commands(f"uv pip install --system --no-deps --no-sources -e {target}")
    image = _with_metadata(image, ROOT, "/app").add_local_dir(ROOT / "src", "/app/src", copy=True)
    image = image.run_commands(
        "uv pip install --system --no-deps --no-sources -e /app",
        f'python -c "import {PACKAGE}; from typing_extensions import sentinel"',
    )
    image = image.env({"APP_NAME": APP_NAME, "VOLUME_NAME": VOLUME_NAME, "MIN_CONTAINERS": str(MIN_CONTAINERS)})
    if FRONTEND_DIST:   # read at run time, so not built into the image; every copy=False add goes last
        image = image.add_local_dir(ROOT / FRONTEND_DIST, FRONTEND_REMOTE)
    return image


image = _build_image() if modal.is_local() else modal.Image.debian_slim()   # a container never rebuilds it
app = modal.App(APP_NAME, image=image)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)


def _answers(probe, *, attempts: int, every: float, what: str) -> None:
    """Wait for a process to ANSWER, not for its port to open."""
    for _ in range(attempts):
        if probe():
            return
        time.sleep(every)
    raise RuntimeError(f"{what} did not answer within {attempts * every:.0f}s")


# --- STORES (continued) --------------------------------------------------------------------------------------------
def _start_arcadedb(data_dir: str, password: str) -> None:
    os.makedirs(data_dir, exist_ok=True)
    env = {**os.environ, "ARCADEDB_OPTS_MEMORY": ARCADEDB_HEAP,
           "JAVA_OPTS": f"-Darcadedb.server.rootPassword={password} -Darcadedb.server.databaseDirectory={data_dir}"}
    log = open(f"{data_dir.rstrip('/')}.log", "a")   # noqa: SIM115 -- beside the data, never inside it
    server = subprocess.Popen([f"{ARCADEDB_HOME}/bin/server.sh"], env=env, stdout=log, stderr=log)
    atexit.register(_stop_arcadedb, server)          # the moment it exists, before the wait
    _answers(lambda: subprocess.run(
        ["curl", "-sf", "-u", f"root:{password}", "http://127.0.0.1:2480/api/v1/databases"],
        capture_output=True, check=False).returncode == 0, attempts=60, every=2, what="ArcadeDB")


def _stop_arcadedb(server: subprocess.Popen) -> None:
    """SIGTERM runs ArcadeDB's shutdown hook; wait, bounded, and never kill (the container is leaving anyway)."""
    print("[stop] ArcadeDB", flush=True)
    server.terminate()
    try:
        server.wait(timeout=15)
    except subprocess.TimeoutExpired:
        print("[stop] ArcadeDB did not close within 15s; left to the platform", flush=True)


# --- The web function ----------------------------------------------------------------------------------------------
@app.function(volumes={MOUNT: volume}, secrets=[modal.Secret.from_name(SECRET_NAME)],
              cpu=2.0, memory=4096, timeout=900, scaledown_window=300,
              min_containers=MIN_CONTAINERS, max_containers=1)   # one writer per store on the Volume
@modal.concurrent(max_inputs=100)                                # one container serves many requests at once
@modal.asgi_app()
def web():
    started = time.monotonic()
    os.environ.update(container_env())
    if WITH_ARCADEDB:
        _start_arcadedb(ARCADEDB_DATA, os.environ["ARCADEDB_PASSWORD"])
        print(f"[start] ArcadeDB answered after {time.monotonic() - started:.1f}s", flush=True)
    module, factory = APP_FACTORY.split(":")
    web_app = getattr(importlib.import_module(module), factory)()
    if os.path.isdir(FRONTEND_REMOTE):
        _serve_frontend(web_app)
    print(f"[start] serving after {time.monotonic() - started:.1f}s", flush=True)
    return web_app


def _serve_frontend(web_app) -> None:
    """The built front end, after the app's own routes so the API wins. A path that is not a file gets `index.html`,
    so a deep link the front end routes itself (`/cases/123`) loads instead of answering 404."""
    from fastapi.responses import FileResponse

    root = os.path.realpath(FRONTEND_REMOTE)

    @web_app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        target = os.path.realpath(os.path.join(root, path))
        if target.startswith(root + os.sep) and os.path.isfile(target):
            return FileResponse(target)
        return FileResponse(os.path.join(root, "index.html"))
