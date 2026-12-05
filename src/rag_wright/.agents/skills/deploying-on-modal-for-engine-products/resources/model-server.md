# Recipe: an open model served by vLLM on Modal

An open-weight model behind an OpenAI-compatible vLLM server, on a GPU of your choice, used by your code like any
other model: through `model=` or `EngineConfig.models`. Read the skill's `SKILL.md` first: this recipe applies its
rules to this shape and does not repeat them.

The template is [`templates/model_server.py`](../templates/model_server.py), with its gate
[`templates/rw_gate.py`](../templates/rw_gate.py); its guards are
[`templates/modal_guards.py`](../templates/modal_guards.py). Unlike the web app and the job, you do not copy it: the
engine deploys it for you. The locked Qwen setup the engine defaults to, and the failures that shaped this
template, are the `qwen-vllm-modal` skill (ADR-0110, ADR-0132).

## Deploy it through the engine

```python
from rag_wright.api import ModelServerSpec, adeploy_model_server, amodel_server_status, astop_model_server

spec = ModelServerSpec(name="acme-qwen", max_num_seqs=32)   # the locked Qwen setup; name = the Modal app
server = await adeploy_model_server(spec)                    # modal deploy, wait for /health, register a profile
# server.model_id ("qwen3.8-27b-modal@acme-qwen") goes in EngineConfig.models or any model= argument
status = await amodel_server_status(spec)                    # deployed / running / healthy / weights_cached
await astop_model_server(spec.name)                          # stops billing
```

`adeploy_model_server` refuses to deploy without the server's API key in the variable `api_key_env` names (default
`VLLM_API_KEY`): Modal's web endpoint is public and that key is its only gate. `amodel_server(spec)` reconnects from
another process without deploying.

## Another model

The server is the same for every model; what differs is in the spec and in one model profile.

1. **The profile the server is called with.** The server registers a copy of the profile `spec.profile` names, with
   the server's own endpoint, served name and concurrency ceiling. The profile holds how the model is called: its
   structured-output method and its per-call settings in vLLM's spelling (`chat_template_kwargs`). The default,
   `qwen3.8-27b-modal`, carries Qwen's thinking switches; another model needs its own, registered first:

   ```python
   from rag_wright.api import ModelProfile, register_model_profile

   register_model_profile(ModelProfile(model_id="acme-small-vllm", backend="vllm",
                                       structured_method="json_schema"))   # served name, endpoint: from the spec
   ```

   The deploy refuses a `profile` that is not registered, before anything deploys. Measure the structured-output
   method on the model before you rely on it (the `qwen-vllm-modal` skill records what one model needed).
2. **The spec.** Set `model` (the weights' repository), `served_name` (what callers ask for), `gpu`, `max_len`,
   `kv_cache_dtype`, `gpu_util`, `max_num_seqs`, and the model's vLLM parsers: `tool_parser` and `reasoning_parser`
   default to Qwen's, so set them to the model's own or to `""` (off). `host_memory_mb` (default 65536, the 27B's)
   is the host RAM the container reserves, and bills: the sleeping weights sit there for the snapshot, so a small
   model needs its weights' size plus headroom, not 64 GiB.

## Size it to the GPU

Weights plus the KV cache must fit `gpu_util` of the GPU's memory, and the KV cache sets how many sequences run at
once. Arithmetic, before any deploy:

- weights: parameters x bytes per parameter (2 for bf16, ~1 for FP8);
- KV cache per token: layers x 2 x KV heads x head dimension x bytes (2 for bf16, 1 with `kv_cache_dtype="fp8"`);
- sequences at once: (GPU memory x `gpu_util` - weights - vLLM's overhead) / (KV per token x `max_len`).

The KV formula counts every layer as full attention; a hybrid model (sliding-window or linear-attention layers, as
the default Qwen) grows KV only on its full-attention layers, so it fits more. For example, Granite 4.2 8B (8.8 B
parameters; 40 layers, 8 KV heads of 128, all full attention) on a 24 GB L4 at `gpu_util=0.90`: bf16 weights are
~17.6 GB, leaving ~4 GB for the KV cache at 160 KB per token (2.5 GiB per 16K sequence), so one 16K sequence; FP8
weights (~9.6 GB) leave ~11 GB, about four, eight with an FP8 KV cache. Native FP8 compute needs Ada or Hopper (L4,
H100); Ampere (A10G, A100) runs FP8 weights through weight-only kernels, a memory saving without the speed (the
locked Qwen setup runs FP8 weights on an A100). Set `max_num_seqs` to what fits, and keep your client's concurrency
below it.

## The shape

- **One container, many requests.** `max_containers=1` with `@modal.concurrent(max_inputs=MAX_NUM_SEQS)`: vLLM
  batches inside the one container. Without `@modal.concurrent` Modal hands the container one request at a time and
  vLLM's batching never fills.
- **A cold start restored from a GPU snapshot** at tensor parallel 1: the first boots start vLLM, warm it and put
  it to sleep with the weights in host RAM, and Modal snapshots that; a restore only wakes vLLM (~13 s for the 27B,
  ADR-0132). Stopping the app discards the snapshots, so let it scale to zero between uses instead.
- **vLLM on loopback, the gate on the public port**: sleep mode needs vLLM's unauthenticated dev routes, so only
  `/v1/*` and `/health` are forwarded (`rw_gate.py`).
- **The weights on a Volume shared by every server** (`rw-hf-cache`, in the Hugging Face cache layout), so a second
  server of the same model, or a redeploy, downloads nothing; `weights_cached` in the status says which.
- **The vLLM image is pinned** (`VLLM_IMAGE`, `vllm/vllm-openai:v0.34.0`, the digest `:latest` had on 2026-12-05).
  `:latest` moves under you: a redeploy could change the server with no change of yours. Move the pin as its own
  change, and check the model's architecture and parsers are in that vLLM release.
- **Status never wakes it, nor keeps it awake**: `amodel_server_status` reads only Modal's records (the app, its
  container count, the weights Volume). A request to a scaled-down server starts a cold start, and a request to a
  running one restarts its idle window: MD-7 polled `/health` each minute and an idle L4 stayed up past 1,100 s
  against its 600 s window. `check_health=True` asks `/health` once; never put it in a loop.

## Measured (MD-7: Granite 4.2 8B FP8 on one L4, through `adeploy_model_server`)

One deploy, single observations; directions, not targets. The spec: `model="ibm-granite/granite-4.2-8b-fp8"`,
`served_name="ibm-granite/granite-4.2-8b"`, `gpu="L4:1"`, `kv_cache_dtype="fp8"`, `max_len=16384`, `gpu_util=0.90`,
`tool_parser="qwen3_coder"`, `reasoning_parser="nemotron_v3"` (the built-in parser the model card names; its own
`granite_thinking_parser` is a plugin file the template does not carry), `host_memory_mb=24576`, `max_num_seqs=8`; a
profile `granite-4.2-8b-modal` registered first (function calling; thinking off on structured and free-text calls via
`chat_template_kwargs`, on for agent turns: the same switch as Qwen's).

| | |
|---|---|
| image build on the pinned `vllm/vllm-openai:v0.34.0` | 149 s, once |
| first boot: weights download, warm-up, GPU snapshot | ready 281 s after the deploy returned |
| GPU memory in use (`nvidia-smi`, L4 23,034 MiB) | 19,795 MiB (`gpu_util=0.90`) |
| cold start restored from the snapshot | ready after 22.5 s |
| structured call (function calling) | 4.6 s, correct |
| free-text call on the engine's path (`astream_text`, thinking off) | 3.35 s |
| tag-parsed call (ADR-0045), async / sync | 2.3 s / 2.0-2.7 s (one 16.4 s, the first sync call after the cold start) |
| idle until scaled down, status polled each minute | 655-679 s against the 600 s window |

Found here and fixed: free-text and tag-parsed calls sent synchronously carried none of the profile's free-text
settings, so the model thought on each (25.5 s for a tag-parsed call); and status asked `/health` of a running
server, which restarted its idle window, so a status poll each minute kept the L4 up past 1,100 s.

## Checklist (on top of `SKILL.md`'s)

```
[ ] a profile registered for the model, its structured-output method measured; spec.profile names it
[ ] the spec's model, served name, GPU, context, KV dtype and the model's own parsers (or "" off)
[ ] weights + KV cache sized to the GPU; max_num_seqs what fits; client concurrency below it; host_memory_mb sized
[ ] the API key in the variable api_key_env names, never a default
[ ] the vLLM image pinned; a move of the pin checked against the model's architecture and parsers
[ ] called through server.model_id after the deploy; status read without waking it; stopped when done
```
