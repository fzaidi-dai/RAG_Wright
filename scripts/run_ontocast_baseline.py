"""OD-3: the OntoCast baseline on the ontology derivation gold (docs/specs/ontology-registry-derivation/plan.md).

OntoCast (Apache-2.0) runs in its OWN environment, never the engine's: point `--ontocast` at its `ontocast` command.
The model is the Qwen3.8-27B server on Modal (`qwen-vllm-modal` skill), reached as an OpenAI-compatible endpoint.

    uv run python scripts/run_ontocast_baseline.py prepare --work DIR
    uv run python scripts/run_ontocast_baseline.py run --work DIR --experiment derive|augment --ontocast PATH \
        --base-url URL [--limit N]
    uv run python scripts/run_ontocast_baseline.py score --work DIR --experiment derive|augment

prepare  writes the 60 TED notices as text, the seed catalog (the gold minus its held-out terms) and the hold-out.
run      runs `ontocast process` (ontology only) over the notices: `derive` with an empty catalog, `augment` with
         the seed and vector-retrieved context; streams X/N from the per-notice ontology files it writes. OntoCast
         reaches the server through a local proxy that turns Qwen's thinking off (OntoCast cannot: it sends only
         `reasoning_effort`, which Qwen ignores, and Qwen's reasoning on OntoCast's prompts filled the 16K context
         and left the answer empty) and logs every call to `calls.jsonl` (tokens, finish reason, seconds).
score    reads every term OntoCast minted outside the seed, as an `OntologyProposal`, and scores it with the OD-2
         eval and the three-step matcher (Jev); writes `score.json` under the experiment's directory.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import rdflib
from rdflib import OWL, RDF, RDFS, XSD, URIRef
from rdflib.namespace import DCTERMS, SKOS, Namespace

SCHEMA = Namespace("https://schema.org/")

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "tests" / "ontology_derivation" / "gold"
CPV = "http://data.europa.eu/cpv/cpv/"
DOMAIN = "http://derived.example/"
FIELDS = [("BT-21-Procedure", "Title"), ("BT-24-Procedure", "Description"), ("BT-21-Lot", "Lot title"),
          ("BT-24-Lot", "Lot description"), ("selection-criterion-description-lot", "Selection criteria"),
          ("award-criterion-name-lot", "Award criteria"), ("award-criterion-description-lot", "Award criterion"),
          ("additional-information-lot", "Additional information")]


def log(message: str) -> None:
    print(message, flush=True)


def _notices() -> list[dict]:
    return [json.loads(line) for line in (GOLD / "ted" / "notices.jsonl").read_text().splitlines()]


def _graph() -> rdflib.Graph:
    graph = rdflib.Graph()
    for path in sorted(json.loads((GOLD / "manifest.json").read_text())["sha256"]):
        if path.endswith(".ttl"):
            graph.parse(GOLD / path)
    return graph


def _gold(hold_out: float = 1 / 3):
    """The gold; `hold_out=1.0` for `derive`, which is given no seed: every supported term is then one to find, and
    no match is a duplicate."""
    from rag_wright.evals.ontology import build_ontology_gold

    notices = _notices()
    prose = [json.dumps({k: v for k, v in n.items() if k != "classification-cpv"}) for n in notices]
    return build_ontology_gold(_graph(), prose, hold_out=hold_out,
                               also_supported={CPV + c for n in notices for c in n["classification-cpv"]})


def _text(notice: dict) -> str:
    """A notice as plain text: its English fields under headings (lists one item per line)."""
    parts = [f"Contract notice {notice['publication-number']}"]
    for key, heading in FIELDS:
        value = notice.get(key)
        if value:
            lines = value if isinstance(value, list) else [value]
            parts.append(f"{heading}:\n" + "\n".join(f"- {v}" if len(lines) > 1 else str(v) for v in lines))
    return "\n\n".join(parts) + "\n"


def prepare(work: Path) -> None:
    from rag_wright.evals.ontology import seed_graph

    (work / "notices").mkdir(parents=True, exist_ok=True)
    for notice in _notices():
        (work / "notices" / f"{notice['publication-number']}.txt").write_text(_text(notice))
    gold = _gold()
    seed = seed_graph(_graph(), gold)
    (work / "seed").mkdir(exist_ok=True)
    epo = rdflib.Graph()
    cpv = rdflib.Graph()
    headers = set(seed.subjects(RDF.type, OWL.Ontology))
    for s, p, o in seed:  # ePO's six module headers (IRIs with fragments) are replaced by one below
        if s in headers:
            continue
        (cpv if str(s).startswith(CPV) or str(s) == CPV.rstrip("/") else epo).add((s, p, o))
    # OntoCast catalogs one ontology per file, identified by an IRI WITHOUT a fragment, and shows the model each
    # ontology's dcterms:description to choose a document's home (docs: concepts/ontologies_and_facts.md).
    for graph, iri, title, description in (
            (epo, "http://data.europa.eu/a4g/ontology", "eProcurement Ontology (ePO)",
             "The eProcurement Ontology describes European public procurement: procedures, lots, notices, buyers, "
             "tenderers, tenders, award and selection criteria, contracts and their terms, as published in public "
             "procurement notices."),
            (cpv, CPV.rstrip("/"), "CPV division 45: construction work",
             "The Common Procurement Vocabulary's construction-work codes: the kinds of works a public contract "
             "buys, such as site preparation, building and civil engineering works, installation and completion.")):
        header = URIRef(iri)
        graph.add((header, RDF.type, OWL.Ontology))
        graph.add((header, DCTERMS.title, rdflib.Literal(title)))
        graph.add((header, DCTERMS.description, rdflib.Literal(description)))
    epo.serialize(work / "seed" / "epo_seed.ttl", format="turtle")
    cpv.serialize(work / "seed" / "cpv45_seed.ttl", format="turtle")
    (work / "held_out.json").write_text(json.dumps(sorted(gold.held_out), indent=1))
    log(f"[prepare] {len(_notices())} notices, seed {len(epo)}+{len(cpv)} triples, {len(gold.held_out)} held out")


MAX_ANSWER_TOKENS = 4096  # about twice the longest sound answer measured; Qwen at temperature 0 sometimes repeats
#                          itself until the context is full (3,552-5,911 tokens, unparsable, 1-2 minutes each)


def _proxy(upstream: str, calls: Path, port: int) -> None:
    """Serve `upstream` (an OpenAI-compatible base URL) on 127.0.0.1:`port` in a thread: every chat completion is
    sent with Qwen's thinking off and an answer cap, and one JSON line per call goes to `calls`."""
    import httpx
    import uvicorn
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    client = httpx.AsyncClient(timeout=900)
    lock = threading.Lock()

    async def forward(request: Request) -> Response:
        body = await request.body()
        path = request.path_params["path"]
        if path.endswith("chat/completions"):
            payload = json.loads(body)
            payload["chat_template_kwargs"] = {**payload.get("chat_template_kwargs", {}), "enable_thinking": False}
            payload.setdefault("max_tokens", MAX_ANSWER_TOKENS)
            body = json.dumps(payload).encode()
        started = time.perf_counter()
        headers = {k: v for k, v in request.headers.items() if k.lower() in ("authorization", "content-type")}
        reply = await client.request(request.method, f"{upstream.rstrip('/')}/{path}", content=body, headers=headers)
        if path.endswith("chat/completions"):
            try:
                data = reply.json()
                usage, choice = data.get("usage") or {}, (data.get("choices") or [{}])[0]
                row = {"status": reply.status_code, "seconds": round(time.perf_counter() - started, 1),
                       "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                       "finish_reason": choice.get("finish_reason"),
                       "content_chars": len((choice.get("message") or {}).get("content") or "")}
            except ValueError:
                row = {"status": reply.status_code, "seconds": round(time.perf_counter() - started, 1), "body": "not json"}
            with lock, open(calls, "a") as sink:
                sink.write(json.dumps(row) + "\n")
        return Response(reply.content, status_code=reply.status_code,
                        media_type=reply.headers.get("content-type", "application/json"))

    app = Starlette(routes=[Route("/{path:path}", forward, methods=["GET", "POST"])])
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
    time.sleep(1.5)


def run(work: Path, experiment: str, ontocast: str, base_url: str, limit: int | None) -> None:
    out = work / experiment
    out.mkdir(exist_ok=True)
    port = 8765
    _proxy(base_url, out / "calls.jsonl", port)
    base_url = f"http://127.0.0.1:{port}"
    inputs = work / "notices"
    if limit:  # a smoke run over the first notices only
        inputs = work / f"notices_first_{limit}"
        inputs.mkdir(exist_ok=True)
        for path in sorted((work / "notices").glob("*.txt"))[:limit]:
            (inputs / path.name).write_text(path.read_text())
    total = len(list(inputs.glob("*.txt")))
    env = {**os.environ, "LLM_PROVIDER": "openai", "LLM_BASE_URL": base_url, "LLM_API_KEY": os.environ["VLLM_API_KEY"],
           "LLM_MODEL_NAME": "Qwen/Qwen3.8-27B", "LLM_TEMPERATURE": "0", "LLM_MAX_INFLIGHT": "16",
           "LLM_REQUEST_TIMEOUT_SECONDS": "600", "RENDER_MODE": "ontology", "CURRENT_DOMAIN": DOMAIN.rstrip("/"),
           "ONTOCAST_CACHE_DIR": str(work / "cache"), "PARALLEL_WORKERS": "8", "MAX_VISITS_PER_NODE": "2"}
    if experiment == "augment":
        env |= {"ONTOLOGY_CONTEXT_MODE": "selected_vector_search_ontology", "LANCEDB_ENABLED": "true",
                "LANCEDB_DATA_DIR": str(work / "lancedb"), "EMBEDDING_MODEL_NAME": "BAAI/bge-m3",
                "EMBEDDING_DIMENSION": "1024"}
    seed = str(work / "seed") if experiment == "augment" else ""
    cmd = [ontocast, "process", "--input-path", str(inputs), "--output-dir", str(out), "--ontology-dir", seed]
    log(f"[run] {experiment}: start, {total} notices -> {out}")
    started = time.perf_counter()
    with open(out / "ontocast.log", "w") as sink:
        proc = subprocess.Popen(cmd, env=env, stdout=sink, stderr=subprocess.STDOUT)
        seen, beat = -1, time.perf_counter()
        while proc.poll() is None:
            done = len(list(out.glob("*.ontology.ttl")))
            if done != seen:
                seen = done
                log(f"[run] {experiment} {done}/{total} ({time.perf_counter() - started:.0f}s)")
            time.sleep(15)
            if time.perf_counter() - beat < 60:
                continue
            beat = time.perf_counter()
            calls = (out / "calls.jsonl").read_text().splitlines() if (out / "calls.jsonl").exists() else []
            cut = sum('"finish_reason": "length"' in c for c in calls)
            log(f"[alive] {experiment} {done}/{total}, {len(calls)} model calls, {cut} cut off "
                f"({time.perf_counter() - started:.0f}s)")
    done = len(list(out.glob("*.ontology.ttl")))
    log(f"[run] {experiment}: exit {proc.returncode}, {done}/{total} ontology dumps, "
        f"{time.perf_counter() - started:.0f}s; log {out / 'ontocast.log'}")
    sys.exit(proc.returncode)


def _final_versions(out: Path) -> list[Path]:
    """Each ontology's last dump. A dump is the WHOLE ontology version a notice left (versions chain one to the next,
    1.0.0 upward); a union of dumps would keep terms a later consolidation removed or renamed."""
    latest: dict[str, tuple[tuple[int, ...], Path]] = {}
    for path in out.glob("*.ontology.ttl"):
        graph = rdflib.Graph().parse(path)
        for iri in graph.subjects(RDF.type, OWL.Ontology):
            version = tuple(int(x) for x in str(graph.value(iri, OWL.versionInfo) or "0").split("."))
            if str(iri) not in latest or version > latest[str(iri)][0]:
                latest[str(iri)] = (version, path)
    return [path for _, path in latest.values()]


def _proposal(work: Path, experiment: str):
    """Every term OntoCast declared outside the seed, as new terms of one proposal (its labels, parent, domain,
    range and scheme as OntoCast wrote them; relations to the seed by IRI). OntoCast states domains and ranges as
    `schema:domainIncludes` / `schema:rangeIncludes`, read like `rdfs:domain` / `rdfs:range`; a datatype range
    (`xsd:`) is not a class and is left out."""
    from rag_wright.contracts.ontology_derivation import OntologyProposal, ProposedTerm

    seed_iris = {str(s) for s in _graph().subjects()} - set(json.loads((work / "held_out.json").read_text()))
    graph = rdflib.Graph()
    for path in _final_versions(work / experiment):
        graph.parse(path)
    kinds = ((OWL.Class, "class"), (OWL.ObjectProperty, "object_property"),
             (OWL.DatatypeProperty, "datatype_property"), (SKOS.Concept, "value"))
    terms: dict[str, ProposedTerm] = {}
    for rdf_type, kind in kinds:
        for node in graph.subjects(RDF.type, rdf_type):
            iri = str(node)
            if not isinstance(node, URIRef) or iri in seed_iris or iri in terms:
                continue
            label = graph.value(node, RDFS.label) or graph.value(node, SKOS.prefLabel) or iri.rsplit("/", 1)[-1]
            parent = graph.value(node, SKOS.broader if kind == "value" else RDFS.subClassOf)
            terms[iri] = ProposedTerm(
                id=iri, kind=kind, label=str(label),
                definition=str(graph.value(node, RDFS.comment) or graph.value(node, SKOS.definition) or "") or None,
                parent=str(parent) if isinstance(parent, URIRef) else None,
                domain=[str(d) for p in (RDFS.domain, SCHEMA.domainIncludes) for d in graph.objects(node, p)
                        if isinstance(d, URIRef)],
                range=[str(r) for p in (RDFS.range, SCHEMA.rangeIncludes) for r in graph.objects(node, p)
                       if isinstance(r, URIRef) and not str(r).startswith(str(XSD))],
                in_scheme=str(graph.value(node, SKOS.inScheme)) if graph.value(node, SKOS.inScheme) else None)
    return OntologyProposal(namespace=DOMAIN, new_terms=list(terms.values()))


async def score(work: Path, experiment: str) -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder
    from rag_wright.evals.ontology import gold_terms, match_proposal, score_ontology_proposal
    from rag_wright.ontology.matching import TermMatcher, jev_judge

    load_dotenv(ROOT / ".env")
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    gold = _gold(1.0 if experiment == "derive" else 1 / 3)
    proposal = _proposal(work, experiment)
    log(f"[score] {experiment}: {len(proposal.new_terms)} new terms; matching ({len(proposal.new_terms)} judge calls "
        "at most)")
    embedder = BGEM3Embedder()
    matcher = TermMatcher(gold_terms(gold), embed=lambda texts: embedder.encode_batch(texts)[0], judge=jev_judge())
    matches = await match_proposal(gold, proposal, matcher)
    result = score_ontology_proposal(gold, proposal, matches=matches, recall=0.0, non_duplicate=0.0, attachment=0.0)
    (work / experiment / "score.json").write_text(json.dumps(
        {"gate": result.gate, "diagnostics": result.diagnostics, "matches": matches}, indent=1))
    log(f"[score] {experiment}: {json.dumps(result.gate)}")
    log(f"[score] recall by kind {result.diagnostics['recall_by_kind']}; duplicates {len(result.diagnostics['duplicates'])}"
        f"; for review {len(result.diagnostics['for_review'])}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["prepare", "run", "score"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--experiment", choices=["derive", "augment"])
    parser.add_argument("--ontocast")
    parser.add_argument("--base-url")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.work)
    elif args.action == "run":
        run(args.work, args.experiment, args.ontocast, args.base_url, args.limit)
    else:
        asyncio.run(score(args.work, args.experiment))


if __name__ == "__main__":
    main()
