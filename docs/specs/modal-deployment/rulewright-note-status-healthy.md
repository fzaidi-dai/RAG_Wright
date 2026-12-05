# Note for RuleWright: `amodel_server_status` no longer asks `/health` by default

**What changed (engine, MD-7, on `main`).** `amodel_server_status(spec)` now reads only Modal's records and sends the
server no request. `ModelServerStatus.healthy` is now `Optional[bool]`:

- `False` when nothing is running (known without asking);
- `None` for a running server, unless you pass `check_health=True`;
- with `check_health=True`, whether a running server answers `/health` (`False` while it starts).

**Why.** Each `/health` request restarted the server's idle window. In a live test, polling status once a minute
kept an idle L4 up, and billing, past 1,100 s against its 600 s scaledown window. With the change, the same polling
let it scale down about 11 minutes after the last real request.

**What to change in RuleWright.** `scripts/model_server.py`'s status command prints
`("" if state.healthy else "  (scaled to zero, or still starting)")`. For a running server it would now print
`healthy: None (scaled to zero, or still starting)` next to `running: True`, which contradicts itself. Either:

- pass `check_health=True` in that one-off operator command (one request; never put it in a loop), or
- print `unknown` when `healthy is None`.

The docstring at `scripts/model_server.py` lines 87-94, which says the call "asks `/health` only of a container that
is already running", needs the same update. Nothing else breaks: the deploy log and
`tests/test_model_server.py` read only `deployed`, `running` and `weights_cached`.

**Also on `main` (no action needed).** `ModelServerSpec` gains `profile` (default `qwen3.8-27b-modal`, so
`qwen3.8-27b-modal@<name>` is unchanged; `_TEMPLATE_PROFILE` is kept for your mirror test) and `host_memory_mb`
(default 65536, as before). The server class is now `VllmServer`; a server deployed earlier as `QwenServer` is still
found. Your model-server tests pass against the engine tree.
