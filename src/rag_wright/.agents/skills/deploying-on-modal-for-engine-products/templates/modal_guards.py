"""Guards for a Modal deploy script, read from its AST (never its text): the rules of the
`deploying-on-modal-for-engine-products` skill whose wrong answer only a deployment would show.

    from modal_guards import violations
    assert violations(Path("deploy/modal_app.py").read_text()) == []

The job rules apply to each Modal function the script triggers itself (`.remote`, `.spawn`, `.map`): an explicit
timeout, a fan-out sized to the container cap, a worker that commits its Volume, failures returned rather than raised,
no GPU on the function that only waits, and a local entrypoint that triggers one function, once, and never
spawns: the orchestration runs in the cloud, not on your machine.

Copy it beside your own tests. Each rule was planted broken in the engine's tests and seen to fail; do the same for
any rule you add. Pass `stores_in_container=True` for a script that runs its stores in the container: then one
container is the only writer and no memory snapshot is taken.
"""
from __future__ import annotations

import ast
import re

_BUILD_STEPS = {"apt_install", "pip_install", "uv_pip_install", "run_commands", "env", "workdir", "entrypoint",
                "dockerfile_commands", "run_function", "uv_sync", "pip_install_from_requirements"}
_ADDS = {"add_local_dir", "add_local_file", "add_local_python_source"}
_SECRET_NAME = re.compile(r"(?i)(password|secret|token|api_key|_pw)$")
_SECRET_IN_TEXT = re.compile(r"(?i)(password|secret|token)\s*=\s*[^\s{'\"]")
_WORKSPACE_URL = re.compile(r"[\w-]+--[\w-]+\.modal\.run")
_FAN_OUT = {"map", "starmap", "spawn_map", "for_each"}
_TRIGGERS = _FAN_OUT | {"remote", "spawn"}


def _calls(tree: ast.AST, attr: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr]


def _kw(call: ast.Call, name: str):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _strings(node: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _decorator_calls(node: ast.AST) -> list[ast.Call]:
    return [d for d in getattr(node, "decorator_list", []) if isinstance(d, ast.Call)]


def _decorator_names(node: ast.AST) -> set[str]:
    names = set()
    for d in getattr(node, "decorator_list", []):
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def violations(source: str, *, stores_in_container: bool = False) -> list[str]:
    """Every rule the script breaks, as one line each; empty when it keeps them all."""
    tree = ast.parse(source)
    found: list[str] = []

    constants = {t.id: n.value.value for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                 and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                 for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    for call in _calls(tree, "from_registry"):
        arg = call.args[0] if call.args else None
        tag = (arg.value if isinstance(arg, ast.Constant) else
               constants.get(arg.id, "") if isinstance(arg, ast.Name) else "")   # a module constant names it
        if "alpine" in tag.lower():
            found.append(f"base image {tag!r} is Alpine (musl): no torch wheels")
        if ":" not in tag or tag.endswith(":latest"):
            found.append(f"base image {tag!r} is not pinned to a tag")
        setup = _kw(call, "setup_dockerfile_commands")
        if setup is None or not any("ln -sf" in s and "python" in s for s in _strings(setup)):
            found.append("no python symlink in setup_dockerfile_commands (Modal's bootstrap calls `python`)")
    if _calls(tree, "from_registry") and not any(
            c.args and isinstance(c.args[0], ast.List) and not c.args[0].elts for c in _calls(tree, "entrypoint")):
        found.append("the registry image's entrypoint is not cleared with .entrypoint([])")

    if _calls(tree, "uv_sync"):
        found.append("`Image.uv_sync` builds a venv the container's interpreter never reads")
    for call in _calls(tree, "run_commands"):
        for s in _strings(call):
            if re.search(r"\buv sync\b", s):
                found.append("`uv sync` builds a venv the container's interpreter never reads")
            if any("uv pip install" in part and "--system" not in part for part in re.split(r"&&|;", s)):
                found.append("`uv pip install` without --system")

    # In source order (a script builds its image top to bottom): nothing is built after a run-time (copy=False) add.
    steps = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in _ADDS | _BUILD_STEPS), key=lambda n: (n.func.end_lineno, n.func.end_col_offset))  # the method's own position in a chain
    mounted_at = next((i for i, c in enumerate(steps) if c.func.attr in _ADDS
                       and not (isinstance(_kw(c, "copy"), ast.Constant) and _kw(c, "copy").value is True)), None)
    if mounted_at is not None and any(c.func.attr in _BUILD_STEPS for c in steps[mounted_at:]):
        found.append(f"a build step follows the copy=False add on line {steps[mounted_at].func.end_lineno}")

    decorated = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
    app_calls = [d for n in decorated for d in _decorator_calls(n)
                 if isinstance(d.func, ast.Attribute) and d.func.attr in {"function", "cls"}]
    for call in app_calls:
        vols = _kw(call, "volumes")
        if isinstance(vols, ast.Dict):
            targets = [ast.dump(v) for v in vols.values]
            if len(targets) != len(set(targets)):
                found.append("a Volume is mounted at more than one path")

    owner = {m: c for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for m in c.body}
    for node in decorated:
        names = _decorator_names(node) | _decorator_names(owner.get(node))
        if names & {"asgi_app", "wsgi_app", "web_server"} and "concurrent" not in names:
            found.append(f"{node.name}: a web endpoint without @modal.concurrent serves one request at a time")

    if stores_in_container:
        for call in app_calls:
            limit = _kw(call, "max_containers")
            if not (isinstance(limit, ast.Constant) and limit.value == 1):
                found.append("processes started in the container, but max_containers is not 1 (two writers)")
            snap = _kw(call, "enable_memory_snapshot")
            if isinstance(snap, ast.Constant) and snap.value is True:
                found.append("a memory snapshot of a container running its stores")
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    # Jobs: the rules for each Modal function this script triggers itself (`.remote`, `.spawn`, `.map`, ...).
    specs = {n.name: d for n in decorated if isinstance(n, ast.FunctionDef) for d in _decorator_calls(n)
             if isinstance(d.func, ast.Attribute) and d.func.attr == "function"}

    def triggered(node) -> list[ast.Call]:
        return [c for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                and c.func.attr in _TRIGGERS and isinstance(c.func.value, ast.Name) and c.func.value.id in specs]

    volumes = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and _calls(n.value, "from_name")
               and "Volume" in ast.unparse(n.value) for t in n.targets if isinstance(t, ast.Name)}

    def commits(node, seen: frozenset = frozenset()) -> bool:
        """`node` commits one of this script's Volumes, itself or through a function of this script."""
        if any(isinstance(c.func.value, ast.Name) and c.func.value.id in volumes for c in _calls(node, "commit")):
            return True
        local = {c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        return any(commits(functions[n], seen | {n}) for n in local & functions.keys() - seen)

    def most_calls(body: list) -> int:
        """The most triggering calls one pass through `body` makes: branches that exclude each other count apart."""
        total = 0
        for stmt in body:
            if isinstance(stmt, ast.If):
                total += len(triggered(stmt.test)) + max(most_calls(stmt.body), most_calls(stmt.orelse))
            else:
                total += len(triggered(stmt))
        return total

    for call in triggered(tree):
        name, how = call.func.value.id, call.func.attr
        spec = specs[name]
        if _kw(spec, "timeout") is None:
            found.append(f"{name} runs as a job on Modal's default 300 s timeout")
        if how in _FAN_OUT and _kw(spec, "max_containers") is None:
            found.append(f"{name} is fanned out with no max_containers: size it to the account's container cap")
        if how in _FAN_OUT and _kw(spec, "volumes") is not None and not commits(functions[name]):
            found.append(f"{name} never commits its Volume: a killed run loses the items it finished")
        if how in {"map", "starmap"} and not (isinstance(_kw(call, "return_exceptions"), ast.Constant)
                                              and _kw(call, "return_exceptions").value is True):
            found.append(f"{name}.{how} without return_exceptions=True: the first failing item ends the run")
    for fn in functions.values():
        gpu = _kw(specs[fn.name], "gpu") if fn.name in specs else None
        if triggered(fn) and gpu is not None and not (isinstance(gpu, ast.Constant) and gpu.value is None):
            found.append(f"{fn.name} holds a GPU while it waits for the functions it triggers")
        if "local_entrypoint" in _decorator_names(fn):
            calls = triggered(fn)
            if any(c.func.attr in {"spawn", "spawn_map"} for c in calls):
                found.append(f"{fn.name} spawns from a local entrypoint: the calls are cancelled when it returns")
            looped = any(triggered(loop) for loop in ast.walk(fn)
                         if isinstance(loop, (ast.For, ast.While, ast.ListComp, ast.SetComp, ast.DictComp,
                                              ast.GeneratorExp)))
            if most_calls(fn.body) > 1 or looped:
                found.append(f"{fn.name} orchestrates from your machine (several calls, or one in a loop): what is "
                             "left stops when it disconnects, and detached Modal keeps only the last call alive")

    def stops(handler) -> bool:
        """A signal, or a command that stops (`pg_ctl ... stop`); a message that only SAYS stop does not count."""
        if handler is None:
            return False
        if _calls(handler, "terminate") or _calls(handler, "send_signal"):
            return True
        commands = [c for c in ast.walk(handler) if isinstance(c, ast.Call)
                    and not (isinstance(c.func, ast.Name) and c.func.id == "print")]
        return any(" stop" in s for c in commands for s in _strings(c))

    for fn in functions.values():
        if not _calls(fn, "Popen"):
            continue
        cls = owner.get(fn)
        exit_hooks = [m for m in getattr(cls, "body", []) if "exit" in _decorator_names(m)]
        registered = [c for c in _calls(fn, "register")
                      if isinstance(c.func.value, ast.Name) and c.func.value.id == "atexit"]
        if exit_hooks:   # a class's @modal.exit method is its stop
            if not any(stops(m) for m in exit_hooks):
                found.append(f"{cls.name}'s @modal.exit stops nothing")
        elif not registered:
            found.append(f"{fn.name} starts a process and registers no atexit stop")
        for reg in registered:
            handler = functions.get(reg.args[0].id) if reg.args and isinstance(reg.args[0], ast.Name) else None
            if not stops(handler):
                found.append(f"{fn.name}'s atexit handler stops nothing")
        for call in _calls(fn, "Popen"):
            for stream in ("stdout", "stderr"):
                value = _kw(call, stream)
                if isinstance(value, ast.Attribute) and value.attr == "DEVNULL":
                    found.append(f"{fn.name} discards a started process's {stream} (no log to read)")

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Name) and _SECRET_NAME.search(target.id) and node.value.value:
                    found.append(f"secret literal assigned to {target.id}")
        if isinstance(node, ast.keyword) and node.arg and _SECRET_NAME.search(node.arg) \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and node.value.value:
            found.append(f"secret literal passed as {node.arg}=")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _SECRET_IN_TEXT.search(node.value):
                found.append("a secret written into a string")
            if any("<" not in m for m in _WORKSPACE_URL.findall(node.value)):
                found.append("a workspace URL written into the script")
    return list(dict.fromkeys(found))   # one line per broken rule
