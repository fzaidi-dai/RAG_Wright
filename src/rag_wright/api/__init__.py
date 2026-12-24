"""The engine API layer (ADR-0117): the stable, domain-agnostic surface a product builds on.

EP-API-1 ships the typed config + the opaque workspace handle. Future increments add the per-kind invokers
(EP-API-2), generic `kg_read`/`kg_write` + id/format accessors (EP-API-3), and the options catalog + pluggable
embedders (EP-API-4). The product imports from here; it never reaches the store/embedder/model implementations."""
from __future__ import annotations

from rag_wright.api.config import EngineConfig, EngineOptions, IngestOptions, StoreConfig
# The capability-registration surface lives in capabilities.manifests; re-export it here (PREP-1.5) so the public
# story is uniformly "everything is rag_wright.api". The original import path keeps working — these are the same
# objects, not a fork.
from rag_wright.capabilities.manifests import (
    CapabilityManifest,
    agent_contracts,
    engine_capabilities,
    load_pack,
    publish,
    publish_all,
    register_capability,
)
from rag_wright.capabilities.registry import canonical_capability_slugs, register_canonical_slugs
from rag_wright.api.agents import agent_chat_model
from rag_wright.sandboxes import (OUTPUTS, WORK, BucketMount, HostCopy, OutputStore, ProviderCapabilities,
                                  SandboxBackend, SandboxProfile, SandboxRun, SandboxSession, SnapshotGone, output_store,
                                  register_output_store, register_sandbox_backend, register_sandbox_profile,
                                  sandbox_backend, sandbox_profile)
from rag_wright.trajectories import FileTrajectories, TrajectoryStore, check_trajectory_store, export_trajectory
from rag_wright.trajectories.postgres import PostgresTrajectories, RunSummary
from rag_wright.skills.rlm.query import SubQueries, SubQueryRefused
from rag_wright.capabilities.remote_encoders import query_embedder
from rag_wright.api.answers import (AnswerKind, Condition, EvidenceItem, GeneratedAnswer, Relevance,
                                    RelevanceVerdict, agenerate_answer, ajudge_spans)
from rag_wright.api.documents import (aparse_document, aparse_document_bytes, parse_document,
                                      parse_document_bytes, source_document, pdf_page_count)
from rag_wright.capabilities.parse_audit import BlankPageText, find_blank_pages_with_text
from rag_wright.api.ids import decode_bbox, document_of
from rag_wright.api.discover import Discovered, discover
from rag_wright.contracts.ingestion import (
    BoundaryDecider,
    Extractor,
    IdentifierRule,
    IngestionContractError,
    IngestionTuning,
    IngestSource,
    LayoutItem,
    LayoutKind,
    RecordTableRule,
    RecordWriter,
    Segmenter,
    Span,
    SpanKind,
    SpanTagger,
    TableMode,
    TableRow,
    TaggedSpan,
    Unit,
    UnitExtraction,
    UnitGrouper,
    UnitRepresentative,
    check_extraction,
    check_tiling,
    check_units,
)
from rag_wright.ingestion.builder import (
    DocumentHook,
    DocumentReport,
    UnitsHook,
    IngestionPipeline,
    IngestionReport,
    build_ingestion,
    default_chunk_discoverer,
)
from rag_wright.capabilities.rlm_chunking import BoundaryDiscoverer
from rag_wright.ingestion.evaluate import DocumentEvaluation, IngestionEvaluation, LabelEvaluation, aevaluate_ingestion, evaluate_ingestion
from rag_wright.contracts.evals import CaseChange, EvalComparison, EvalReport, GoldItem, GoldSet, ItemResult, ScorerResult
from rag_wright.evals import (GoldImportError, GoldMapping, aload_gold_set, arun_eval, lenient_match, load_gold_set,
                              rescore_eval, run_eval, checked_by, compare_evals, hold_back, score_answers,
                              score_candidate_choice, score_classification, score_extraction, score_generation,
                              score_ingestion, score_judgment, score_relational, score_retrieval)
from rag_wright.ingestion.tables import table_rows
from rag_wright.contracts.ontology_derivation import (DerivationRequest, OntologyProposal, ProposedTerm, ReviewDecision,
                                                      ReviewItem, SchemaProposal, TermDelta, TermFlag, FlagRequest, FlagsRequest, TermUpdateRequest,
                                                      CoverageRequest, QuestionCoverage)
from rag_wright.store.seam import NOT_NULL, Contains, KgEdge, KgNode, Range
from rag_wright.api.invoke import (MAX_AGENT_DEPTH, AgentLimits, AgentResult, AgentTurn, ainvoke_agent, answer_as,
                                   aread_agent, ainvoke_function, ainvoke_model, ainvoke_subgraph,
                                   capability_index, invoke_model)
from rag_wright.api.kg import (aspan_search, entities_by_name, kg_count, kg_delete, kg_edges, kg_read, kg_update,
                               kg_write, span_positions, span_search)
from rag_wright.capabilities.span_search import SpanHit
from rag_wright.api.tracing import (finish_generation, flush_tracing, start_generation, trace_level, traced_item,
                                    traced_run, traced_step, tracing_on)
from rag_wright.util.redaction import Redaction, register_secret_patterns
from rag_wright.api.credits import (Balance, CreditLedger, Entry, InMemoryLedger, InsufficientCredits, PaymentRequired,
                                    Paywall, SqliteLedger, check_ledger)
from rag_wright.api.metering import (USAGE_META, UsageRecord, UsageSink, caller_of, collected, credits_of, meter_calls, metered,
                                     payment_required, reserve, with_usage)
from rag_wright.models.spend import (CapStatus, InMemorySpend, SpendCap, SpendCapReached, SpendLimits, SpendStore,
                                     SqliteSpend, check_spend_store, no_room_for, spend_scope)
from rag_wright.api.views import HtmlView, PrefabView, ViewCSP, add_views
from rag_wright.api.purchases import Purchase, PurchaseError, StripePurchases, stripe_webhook
from rag_wright.api.usage import (ModelUsage, UsageTotals, cached_input_tokens, measure_usage, record_sandbox_seconds,
                                  record_usage)
from rag_wright.models.profiles import (DecisionModelProfile, ModelPrice, ModelProfile, ModelRole, profile_for,
                                      register_decision_profile, register_model_profile)
from rag_wright.api.workspace import (
    WorkspaceHandle,
    drop_workspace,
    migrate_span_fields,
    open_workspace,
    pack_store,
    rebuild_vector_indexes,
    temporary_workspace,
    use_workspace_models,
    warm_vector_indexes,
)
from rag_wright.models.model_servers import (
    ModelServer,
    ModelServerNotDeployed,
    ModelServerSpec,
    ModelServerStatus,
    adeploy_model_server,
    amodel_server,
    amodel_server_status,
    astop_model_server,
    await_model_server,
    stop_model_server,
)

__all__ = [
    "EngineConfig", "StoreConfig", "EngineOptions", "IngestOptions", "WorkspaceHandle", "open_workspace", "drop_workspace", "migrate_span_fields", "warm_vector_indexes", "rebuild_vector_indexes", "temporary_workspace", "pack_store", "use_workspace_models",
    # PS-19: deploy the self-hosted model server and use it like any model
    "ModelServerSpec", "ModelServer", "adeploy_model_server", "amodel_server", "await_model_server", "stop_model_server",
    "ModelServerNotDeployed", "ModelServerStatus", "amodel_server_status", "astop_model_server",
    "publish", "publish_all",  # PS-38 (G14): write registered capabilities' ARD manifests to a registry root
    "DecisionModelProfile", "register_decision_profile", "ModelProfile", "ModelPrice", "register_model_profile",  # PS-38 (G12)
    "profile_for",  # HD-9: what a model is measured to honour, read by the harness
    "agent_chat_model",  # PS-36: an agent's chat model from a profile, metered and traced
    # ADR-0161: named sandbox profiles where code runs on a model's behalf, over a provider
    "TrajectoryStore", "FileTrajectories", "PostgresTrajectories", "RunSummary", "check_trajectory_store", "export_trajectory",
    "SandboxProfile", "HostCopy", "BucketMount", "ProviderCapabilities", "SandboxRun", "SnapshotGone", "SandboxSession", "SandboxBackend", "OutputStore", "register_sandbox_profile", "register_sandbox_backend", "register_output_store", "sandbox_profile", "sandbox_backend", "output_store", "OUTPUTS", "WORK", "SubQueries", "SubQueryRefused",
    "query_embedder",  # PS-39: the process-wide query embedder, for a seam that holds no workspace
    "ModelRole",  # PS-1 (G17): WorkspaceHandle.model_id(role) and EngineConfig.models need it
    "ainvoke_subgraph", "invoke_model", "ainvoke_model", "ainvoke_function", "capability_index", "discover", "Discovered",
    "kg_read", "kg_write", "kg_edges", "kg_count", "kg_delete", "kg_update", "entities_by_name", "span_positions", "span_search", "aspan_search", "SpanHit", "KgNode", "KgEdge", "NOT_NULL", "Range", "Contains",
    "document_of", "decode_bbox",
    "source_document", "parse_document", "aparse_document", "parse_document_bytes", "pdf_page_count", "aparse_document_bytes",
    "find_blank_pages_with_text", "BlankPageText",  # PS-47: cached parses holding text a VLM invented for a blank page
    "agenerate_answer", "ajudge_spans", "EvidenceItem", "GeneratedAnswer", "AnswerKind",
    "RelevanceVerdict", "Relevance", "Condition",
    "measure_usage", "record_usage", "record_sandbox_seconds", "cached_input_tokens",
    "CreditLedger", "Paywall", "PaymentRequired", "payment_required", "credits_of", "reserve", "InMemoryLedger", "SqliteLedger", "InsufficientCredits", "Balance", "Entry", "check_ledger", "StripePurchases", "stripe_webhook", "Purchase", "PurchaseError", "UsageRecord", "UsageSink", "USAGE_META", "metered",
    "collected", "meter_calls", "with_usage",
    # spend caps: what model calls may cost in a day, a week or a month, for the deployment and each tenant
    "SpendCap", "SpendLimits", "SpendStore", "InMemorySpend", "SqliteSpend", "SpendCapReached", "CapStatus",
    "check_spend_store", "spend_scope", "no_room_for",
    # MA-1 (ADR-0164): views on served MCP tools (MCP Apps)
    "HtmlView", "PrefabView", "ViewCSP", "add_views", "caller_of", "UsageTotals", "ModelUsage", "traced_run", "traced_step",
    "traced_item",
    "tracing_on", "trace_level", "start_generation", "finish_generation", "flush_tracing",  # PS-32: own-generation emitters
    "Redaction", "register_secret_patterns",  # secrets taken out of run records and traces
    "register_capability",
    # G5: a product authors + loads its own pack through the API (no engine internals)
    "CapabilityManifest", "agent_contracts", "ainvoke_agent", "aread_agent", "AgentResult", "AgentTurn", "AgentLimits", "MAX_AGENT_DEPTH", "answer_as", "load_pack", "engine_capabilities", "register_canonical_slugs", "canonical_capability_slugs",
    # ING-1 (ADR-0124): the ingestion hook contracts + the engine-enforced checks
    "LayoutItem", "LayoutKind", "Span", "SpanKind", "TaggedSpan", "Unit", "UnitExtraction", "IngestionContractError",
    "Segmenter", "SpanTagger", "UnitGrouper", "UnitRepresentative", "BoundaryDecider", "Extractor", "RecordWriter",
    "check_tiling", "check_units", "check_extraction",
    # ING-4b: tuning + sources
    "IngestionTuning", "RecordTableRule", "IdentifierRule", "IngestSource", "TableMode",
    "build_ingestion", "default_chunk_discoverer", "BoundaryDiscoverer", "IngestionPipeline", "DocumentHook",
    "UnitsHook", "IngestionReport", "DocumentReport",
    "aevaluate_ingestion", "evaluate_ingestion", "IngestionEvaluation", "DocumentEvaluation", "LabelEvaluation",
    "GoldItem", "GoldSet", "GoldMapping", "GoldImportError", "load_gold_set", "aload_gold_set", "EvalReport",
    "ItemResult", "ScorerResult", "score_classification", "score_candidate_choice", "lenient_match",
    "score_retrieval", "score_relational", "score_extraction", "score_judgment",
    "score_generation", "score_ingestion", "arun_eval", "run_eval", "rescore_eval",
    "score_answers", "checked_by", "compare_evals", "hold_back", "EvalComparison", "CaseChange",
    "table_rows", "TableRow",
    # OD-11 (FR-C.8, ADR-0163): ontology derivation's request, proposal and review (the functions imported on first use)
    "DerivationRequest", "OntologyProposal", "ProposedTerm", "SchemaProposal", "ReviewItem", "ReviewDecision",
    "review_items", "apply_decisions", "emit_additions",
    # OD-13: the workspace's review queue and the ingestion hook that fills it (imported on first use)
    "TermFlag", "ontology_flagger", "flag_terms", "term_flags", "set_flag_status",
    "TermDelta", "update_term", "term_deltas", "term_additions", "FlagRequest", "FlagsRequest", "TermUpdateRequest",
    "CoverageRequest", "QuestionCoverage", "question_coverage",
    # OD-9b: a live PostgreSQL database read as DDL, and what only its data shows (imported on first use)
    "postgres_ddl", "infer_postgres",
    # serving a capability over MCP (imported on first use)
    "build_capability_mcp", "build_catalog_mcp", "scope_resolver",
]


def __getattr__(name: str):
    """The MCP builders and the ontology functions are imported on first use, so importing the API does not load the
    MCP stack or the ontology machinery."""
    if name in ("build_capability_mcp", "build_catalog_mcp", "scope_resolver"):
        from rag_wright.api import mcp

        return getattr(mcp, name)
    if name in ("review_items", "apply_decisions"):
        from rag_wright.ontology import review

        return getattr(review, name)
    if name in ("ontology_flagger", "flag_terms", "term_flags", "set_flag_status"):
        from rag_wright.ontology import flags

        return getattr(flags, name)
    if name in ("update_term", "term_deltas", "term_additions"):
        from rag_wright.ontology import update

        return getattr(update, name)
    if name == "question_coverage":
        from rag_wright.ontology.coverage import question_coverage

        return question_coverage
    if name in ("postgres_ddl", "infer_postgres"):
        from rag_wright.ontology import schema_import

        return getattr(schema_import, name)
    if name == "emit_additions":
        from rag_wright.ontology.derivation import emit_additions

        return emit_additions
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
