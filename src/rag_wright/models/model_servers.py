"""PS-19, MD-6: deploy a self-hosted vLLM model server on Modal and use it like any other model.

`ModelServerSpec`'s defaults are the `qwen-vllm-modal` skill's locked Qwen setup (ADR-0110, Config B); any other
model is a spec with its own weights, GPU and `profile`. Deploying runs the model-server template shipped with the
`deploying-on-modal-for-engine-products` skill (`modal deploy`) with the spec's settings, then waits for the
server's `/health`. Each server registers a model profile with its own endpoint, copied from the spec's `profile` (so
the server is called with that model's settings: Qwen's thinking switches for the default), so `server.model_id` goes
in `EngineConfig.models` or any `model=` argument; no `VLLM_BASE_URL` is needed. The API key comes from the environment
variable the spec names; there is no default key. Needs `modal` (`rag-wright[modal]`) and a Modal login.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from rag_wright.models.profiles import PROFILES, register_model_profile

MODEL_SERVER_SCRIPT = (Path(__file__).resolve().parents[1] / ".agents" / "skills"
                       / "deploying-on-modal-for-engine-products" / "templates" / "model_server.py")
_TEMPLATE_PROFILE = "qwen3.8-27b-modal"  # the default spec's profile (a consumer mirrors this name)
_SERVER_CLASS = "VllmServer"  # the script's server class (a class so Modal can snapshot it, PS-20)
_LEGACY_SERVER_CLASS = "QwenServer"  # its name before MD-6: a server deployed then is still found
_SERVE_METHOD = "serve"  # its web method; that URL is the server's root
WEIGHTS_VOLUME = "rw-hf-cache"  # the Modal Volume the script keeps the Hugging Face weights in (HF cache layout)


class ModelServerNotDeployed(RuntimeError):
    """No deployed model server has this name (never deployed, or stopped)."""

    def __init__(self, name: str):
        super().__init__(f"model server {name!r} is not deployed; deploy it with adeploy_model_server "
                         f"(or check the name matches the deployed one)")
        self.name = name


@dataclass(frozen=True)
class ModelServerSpec:
    """One self-hosted vLLM server on Modal. The defaults are the locked Qwen setup of the `qwen-vllm-modal` skill
    (ADR-0110, Config B): FP8 weights + FP8 KV cache, one A100-80GB, tensor parallel 1, 16K context, 0.95 GPU memory,
    served as `Qwen/Qwen3.8-27B` with the hermes tool parser and the qwen3 reasoning parser, image builder 2025.06.
    `max_num_seqs` has no default: ADR-0110 sets it to the real concurrency target (keep client concurrency below it).
    `name` is the Modal app name, and so the server's URL. `api_key_env` names the environment variable that holds
    the server's API key. `profile` is the registered model profile the server is called with (its structured-output
    method and per-call settings, copied into the server's own profile): another model needs its own, registered
    with `register_model_profile`, and its parsers set (`""` turns one off). `host_memory_mb` is the container's host
    RAM: the sleeping weights live there and in the snapshot (~29 GiB for the 27B), so size it to the model."""

    max_num_seqs: int
    name: str = "rw-qwen3-modal"
    model: str = "Qwen/Qwen3.8-27B-FP8"
    kv_cache_dtype: str = "fp8"
    served_name: str = "Qwen/Qwen3.8-27B"
    gpu: str = "A100-80GB:1"
    tensor_parallel: int = 1
    max_len: int = 16384
    gpu_util: float = 0.95
    tool_parser: str = "hermes"
    reasoning_parser: str = "qwen3"
    image_builder_version: str = "2025.06"
    api_key_env: str = "VLLM_API_KEY"
    profile: str = _TEMPLATE_PROFILE
    host_memory_mb: int = 65536

    def deploy_env(self) -> dict[str, str]:
        """The deploy command's settings, as the skill's documented command passes them."""
        return {
            "APP_NAME": self.name, "MODEL": self.model, "KV_CACHE_DTYPE": self.kv_cache_dtype,
            "SERVED_NAME": self.served_name, "TOOL_PARSER": self.tool_parser,
            "REASONING_PARSER": self.reasoning_parser, "GPU": self.gpu, "TP": str(self.tensor_parallel),
            "MAX_LEN": str(self.max_len), "GPU_UTIL": str(self.gpu_util), "MAX_NUM_SEQS": str(self.max_num_seqs),
            "MODAL_IMAGE_BUILDER_VERSION": self.image_builder_version, "HOST_MEMORY_MB": str(self.host_memory_mb),
        }


@dataclass(frozen=True)
class ModelServer:
    """A deployed server: `model_id` is the model id to use (in `EngineConfig.models` or a `model=` argument);
    `base_url` is its OpenAI-compatible endpoint; `root` is its URL (for `/health`)."""

    name: str
    root: str
    base_url: str
    model_id: str
    served_model_id: str
    api_key_env: str


@dataclass(frozen=True)
class ModelServerStatus:
    """What `amodel_server_status` found. `deployed`: the Modal app exists. `running`: a container is up (the GPU is
    billing); False when scaled to zero after idling. `healthy`: False when nothing runs; for a running container,
    `None` unless `check_health=True`, then whether it answers `/health` (False while it starts). `weights_cached`:
    the spec's model weights are in the weights Volume, so a deploy or cold start skips the download (an empty
    `modal app list` says nothing about this)."""

    name: str
    deployed: bool
    running: bool
    healthy: Optional[bool]
    weights_cached: bool


def _modal_cli(args: list[str], env: dict[str, str]) -> None:
    """Run Modal's CLI (`modal deploy ...`, `modal app stop ...`) with the current interpreter."""
    subprocess.run([sys.executable, "-m", "modal", *args], env=env, check=True)


async def _ask_server(name: str, ask):
    """`await ask(serve_method)` on the deployed server's class: today's name, else the one a server deployed before
    MD-6 has. Raises `ModelServerNotDeployed` when the app has neither."""
    import modal
    from modal.exception import NotFoundError

    for cls in (_SERVER_CLASS, _LEGACY_SERVER_CLASS):
        try:
            return await ask(getattr(modal.Cls.from_name(name, cls)(), _SERVE_METHOD))
        except NotFoundError:
            continue
    raise ModelServerNotDeployed(name)


async def _web_url(name: str) -> str:
    url = await _ask_server(name, lambda serve: serve.get_web_url.aio())  # async form: called in a loop
    if not url:
        raise ModelServerNotDeployed(name)
    return url.rstrip("/")


async def _runners(name: str) -> int:
    """How many containers the server has up, from Modal's stats (no request reaches the server, so nothing wakes)."""
    # a method's handle is bound to the class's backing function, so these are the class's containers
    stats = await _ask_server(name, lambda serve: serve.get_current_stats.aio())
    return stats.num_total_runners


async def _weights_cached(model: str) -> bool:
    """Whether `model`'s weights are in the weights Volume (`hub/models--<org>--<name>/snapshots/<rev>`)."""
    import modal
    from modal.exception import NotFoundError

    snapshots = f"hub/models--{model.replace('/', '--')}/snapshots"
    try:
        return bool(await modal.Volume.from_name(WEIGHTS_VOLUME).listdir.aio(snapshots))
    except NotFoundError:  # no Volume yet, or no such model in it
        return False


def _healthy(root: str, key: Optional[str]) -> bool:
    import httpx

    try:
        return httpx.get(f"{root}/health", headers={"Authorization": f"Bearer {key}"} if key else None,
                         timeout=30).status_code == 200
    except httpx.HTTPError:
        return False


def _require_modal() -> None:
    try:
        import modal  # noqa: F401
    except ImportError as exc:
        raise ImportError("deploying a model server needs `modal`: install `rag-wright[modal]` and log in to Modal "
                          "(`modal token new`)") from exc


def _profile(spec: ModelServerSpec):
    if spec.profile not in PROFILES:
        raise ValueError(f"no model profile {spec.profile!r} to call the server {spec.name!r} with: register one "
                         f"with register_model_profile (its structured-output method and per-call settings)")
    return PROFILES[spec.profile]


def _register(spec: ModelServerSpec, root: str) -> ModelServer:
    model_id = f"{spec.profile}@{spec.name}"
    register_model_profile(_profile(spec).model_copy(update={
        "model_id": model_id, "backend": "vllm", "served_model_id": spec.served_name,
        "base_url": f"{root}/v1", "base_url_env": None, "api_key_env": spec.api_key_env,
        "max_concurrency": spec.max_num_seqs}))
    return ModelServer(name=spec.name, root=root, base_url=f"{root}/v1", model_id=model_id,
                       served_model_id=spec.served_name, api_key_env=spec.api_key_env)


async def await_model_server(server: ModelServer, *, timeout_s: float = 1500, poll_s: float = 15,
                             progress: Callable[[str], object] = print) -> ModelServer:
    """Wait until the server answers `/health`; progress as `i/N`. A cold start restored from the server's snapshot
    is ready ~13 s after its container starts; a boot that builds a snapshot (the first few, and now and then
    another) takes 4-9 minutes (ADR-0132). Raises `TimeoutError` after `timeout_s`."""
    key = os.environ.get(server.api_key_env)
    polls = max(1, int(timeout_s // poll_s)) if poll_s else "?"
    start, i = time.monotonic(), 0
    while True:
        i += 1
        if await asyncio.to_thread(_healthy, server.root, key):
            progress(f"[model-server] {server.name} ready after {time.monotonic() - start:.0f}s")
            return server
        elapsed = time.monotonic() - start
        if elapsed >= timeout_s:
            raise TimeoutError(f"model server {server.name!r} not ready after {elapsed:.0f}s")
        progress(f"[model-server] waiting for {server.name} {i}/{polls} ({elapsed:.0f}s)")
        await asyncio.sleep(poll_s)


async def adeploy_model_server(spec: ModelServerSpec, *, wait: bool = True, timeout_s: float = 1500,
                               poll_s: float = 15, progress: Callable[[str], object] = print) -> ModelServer:
    """Deploy (or redeploy) the server described by `spec` on Modal, register its model profile, and (with `wait`)
    wait for it to be ready. Returns the `ModelServer`; use `server.model_id` as the model. Raises `RuntimeError` when
    the API-key variable is unset, and `ValueError` when `spec.profile` is not registered (nothing is deployed). The server runs (and bills) until `stop_model_server`, or
    until Modal scales it down after 10 idle minutes. Stopping discards the server's snapshots, so the next deploy
    pays snapshot-building boots again (ADR-0132)."""
    _profile(spec)  # before anything deploys: a server nobody can call would bill for nothing
    key = os.environ.get(spec.api_key_env)
    if not key:
        raise RuntimeError(f"set {spec.api_key_env} to the server's API key before deploying")
    _require_modal()
    progress(f"[model-server] deploying {spec.name} ({spec.model}, {spec.gpu}, max_num_seqs={spec.max_num_seqs})")
    env = {**os.environ, **spec.deploy_env(), "VLLM_API_KEY": key}
    await asyncio.to_thread(_modal_cli, ["deploy", str(MODEL_SERVER_SCRIPT)], env)
    server = _register(spec, await _web_url(spec.name))
    progress(f"[model-server] deployed {spec.name} at {server.base_url}; model id {server.model_id}")
    if wait:
        await await_model_server(server, timeout_s=timeout_s, poll_s=poll_s, progress=progress)
    return server


async def amodel_server(spec: ModelServerSpec) -> ModelServer:
    """Reconnect to a server deployed earlier (by this process or another) without redeploying: look up its URL and
    register its model profile. `spec` must match the deployed server (its name and served model). Raises
    `ModelServerNotDeployed` when no server has that name."""
    _require_modal()
    return _register(spec, await _web_url(spec.name))


def stop_model_server(name: str) -> None:
    """Stop the Modal app `name` (stops billing); its URL stops answering."""
    _require_modal()
    _modal_cli(["app", "stop", name, "--yes"], dict(os.environ))


async def amodel_server_status(spec: ModelServerSpec, *, check_health: bool = False) -> ModelServerStatus:
    """Look, without deploying, waking or keeping anything awake: is the server deployed, is a container running
    (billing), and are its model weights cached, all from Modal's records. `check_health=True` also asks a running
    container's `/health` (never a scaled-down one, which a request would cold-start); that is a request, and every
    request restarts the server's idle window, so a loop polling with it keeps the GPU up and billing (MD-7: an idle
    L4 polled each minute stayed up past 1,100 s against its 600 s window). To wait for a server to be ready, use
    `await_model_server`."""
    _require_modal()
    cached = await _weights_cached(spec.model)
    try:
        root = await _web_url(spec.name)
    except ModelServerNotDeployed:
        return ModelServerStatus(spec.name, deployed=False, running=False, healthy=False, weights_cached=cached)
    running = await _runners(spec.name) > 0
    if not running:
        healthy = False   # nothing running answers nothing: known without asking
    elif check_health:
        healthy = await asyncio.to_thread(_healthy, root, os.environ.get(spec.api_key_env))
    else:
        healthy = None
    return ModelServerStatus(spec.name, deployed=True, running=running, healthy=healthy, weights_cached=cached)


async def astop_model_server(name: str) -> None:
    """`stop_model_server` for async code."""
    await asyncio.to_thread(stop_model_server, name)
