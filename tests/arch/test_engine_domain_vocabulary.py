"""PS-R5a: the generic engine carries no domain vocabulary. The import contracts (`test_import_contracts.py`) stop
generic code from IMPORTING a pack; this stops domain KNOWLEDGE from leaking in as text -- prompts, skill files,
discovery text, public docstrings -- which the import-linter cannot see.

- Zero tolerance: the engine's skill files, the engine capability manifests' discovery text, and the docstrings of
  everything `rag_wright.api` and `rag_wright.pack_sdk` export.
- Not covered: the Claude Code skills shipped under `.agents/skills/` (PS-10). They are developer docs that cite the
  reference pack's measured results as worked examples, as they did from `.claude/skills/` before they shipped.
- A ratchet everywhere else in the generic engine: a file's count of domain-term lines may only go down (the
  committed baseline), and a file not in the baseline must have none. Lower the baseline as files are cleaned
  (`uv run pytest tests/arch/test_engine_domain_vocabulary.py --update-baseline` is NOT offered on purpose: edit the
  JSON by hand, downward only).

The vocabulary is the reference contracts pack's: its clause-type labels plus legal terms. Bare "contract" is not
in it (it mostly means an API contract); "contract <domain noun>" is.
"""
from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src" / "rag_wright"
_BASELINE = Path(__file__).with_name("domain_vocabulary_baseline.json")

# Allowed for now, each with the task that removes it (none: PS-R5c retired OKF, the last entry).
_SKILL_ALLOW: dict[str, str] = {}


# The reference contracts pack's clause-type labels (its `FUNCTION_LABELS`, copied before the pack left the engine in ADR-0150),
# copied literally on 2026-12-06 (RX-2) so this guard keeps its strength once the pack leaves the engine.
# Do not trim it: it is the vocabulary the generic engine must not carry.
_FUNCTION_LABELS: tuple[str, ...] = (
    "Document Name", "Parties", "Agreement Date", "Effective Date", "Expiration Date", "Renewal Term",
    "Notice Period To Terminate Renewal", "Governing Law", "Most Favored Nation", "Non-Compete", "Exclusivity",
    "No-Solicit Of Customers", "Competitive Restriction Exception", "No-Solicit Of Employees", "Non-Disparagement",
    "Termination For Convenience", "Rofr/Rofo/Rofn", "Change Of Control", "Anti-Assignment", "Revenue/Profit Sharing",
    "Price Restrictions", "Minimum Commitment", "Volume Restriction", "IP Ownership Assignment", "Joint IP Ownership",
    "License Grant", "Non-Transferable License", "Affiliate License-Licensor", "Affiliate License-Licensee",
    "Unlimited/All-You-Can-Eat-License", "Irrevocable Or Perpetual License", "Source Code Escrow",
    "Post-Termination Services", "Audit Rights", "Uncapped Liability", "Cap On Liability", "Liquidated Damages",
    "Warranty Duration", "Insurance", "Covenant Not To Sue", "Third Party Beneficiary", "Indemnification",
    "Indirect/Consequential Damages Waiver", "Warranty Disclaimer", "Confidentiality", "Royalties", "Payment Terms",
    "Dispute Resolution", "Record Retention", "Security Interest", "Condition Precedent", "Force Majeure",
)


def _pattern() -> re.Pattern:
    terms = [r"\bclauses?\b", r"\bliabilit", r"\blawyers?\b", r"\blegal\b", r"\bindemnif", r"\bcarve-?outs?\b",
             r"\bcuad\b", r"\bacord\b", r"\bcounterpart(y|ies)\b",
             r"\bcontracts? (clause|text|evidence|page|chunk|part(y|ies)|terms?|documents?)\b"]
    labels = [re.escape(label) for label in _FUNCTION_LABELS if len(label) > 6]
    return re.compile("|".join(terms + labels), re.IGNORECASE)


def _hits(text: str) -> list[str]:
    pat = _pattern()
    return [line.strip() for line in text.splitlines() if pat.search(line)]


def test_engine_skill_files_carry_no_domain_vocabulary():
    offenders = {}
    for skill in sorted((_SRC / "skills").glob("*/SKILL.md")):
        if skill.parent.name in _SKILL_ALLOW:
            continue
        hits = _hits(skill.read_text())
        if hits:
            offenders[skill.parent.name] = hits
    assert offenders == {}


def test_engine_capability_discovery_text_carries_no_domain_vocabulary():
    from rag_wright.capabilities.manifests import engine_capabilities

    offenders = {}
    for m in engine_capabilities():
        text = "\n".join([m.display_name or "", m.description or "", *(m.representative_queries or ())])
        hits = _hits(text)
        if hits:
            offenders[m.slug] = hits
    assert offenders == {}


def test_public_api_docstrings_carry_no_domain_vocabulary():
    from rag_wright import api, pack_sdk

    offenders = {}
    for module in (api, pack_sdk):  # both public tiers (PS-8b)
        for name in module.__all__:
            obj = getattr(module, name)
            if not (inspect.isclass(obj) or callable(obj)):
                continue  # a constant's doc is its type's (str, float, ...), not ours
            hits = _hits(inspect.getdoc(obj) or "")
            if hits:
                offenders[f"{module.__name__}.{name}"] = hits
    for mod in sorted((_SRC / "api").glob("*.py")):
        doc = inspect.getdoc(__import__(f"rag_wright.api.{mod.stem}", fromlist=["_"])) or ""
        if _hits(doc):
            offenders[f"rag_wright.api.{mod.stem} (module)"] = _hits(doc)
    assert offenders == {}


def _generic_files() -> dict[str, int]:
    counts = {}
    for f in sorted(_SRC.rglob("*")):
        rel = f.relative_to(_SRC)
        if not f.is_file() or f.suffix not in (".py", ".md") or rel.parts[0] in ("packs", "skills", ".agents"):
            continue
        n = len(_hits(f.read_text(errors="ignore")))
        if n:
            counts[str(rel)] = n
    return counts


def test_generic_engine_domain_vocabulary_only_goes_down():
    baseline = json.loads(_BASELINE.read_text())
    grew = {f: (n, baseline.get(f, 0)) for f, n in _generic_files().items() if n > baseline.get(f, 0)}
    assert grew == {}, f"domain vocabulary grew in generic engine files (now, baseline): {grew}"
