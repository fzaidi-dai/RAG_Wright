"""DD-6 (ADR-0067 #5, AC-no-leak): enforce the de-domaining import boundary with import-linter, IN the test
suite (no separate CI). The GENERIC engine foundation (the store + the de-domained generic primitives) must not
import the reference CONTRACT/COMPLIANCE domain pack -- a re-coupling import fails the committed contract in
`[tool.importlinter]`. A second test proves the linter actually DETECTS a violation, so the first is not vacuous.
"""
from __future__ import annotations

from importlinter.configuration import configure
from importlinter.application.use_cases import lint_imports

configure()  # initialize import-linter's app settings (TIMER etc.) -- the CLI does this; the programmatic API needs it


def test_de_domaining_import_contract_holds():
    # runs the committed [tool.importlinter] contract(s) against the real graph; True == all kept
    assert lint_imports(config_filename="pyproject.toml", no_logo=True) is True


def _proof(tmp_path, root: str, contract: dict) -> bool:
    """Lint one deliberately violated contract through the public API, so the proof registers the contract types
    itself (it does not depend on another test running first). `is_debug_mode` raises a configuration error instead
    of returning False, so a broken proof cannot pass as a caught violation."""
    scalars = {"name", "type", "allow_indirect_imports"}  # every other key is a list: INI lists go one per line
    lines = ["[importlinter]", "root_packages =", f"    {root}", "", "[importlinter:contract:proof]"]
    lines += [f"{key} = {value}" if key in scalars else f"{key} =\n    {value}" for key, value in contract.items()]
    config = tmp_path / "proof.ini"
    config.write_text("\n".join(lines) + "\n")
    return lint_imports(config_filename=str(config), cache_dir=None, is_debug_mode=True, no_logo=True)


def test_import_linter_actually_detects_a_violation(tmp_path, monkeypatch):
    # RED proof (so the green above is not vacuous): a forbidden contract that is GENUINELY violated by the code must be
    # reported broken. The violation is a neutral, temporary package written for this test (`source` really imports
    # `target`), so the proof depends on no module of the engine or of any pack.
    pkg = tmp_path / "rx_import_proof"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "target.py").write_text("VALUE = 1\n")
    (pkg / "source.py").write_text("from rx_import_proof import target\n\nVALUE = target.VALUE\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert _proof(tmp_path, "rx_import_proof", {
        "name": "proof: rx_import_proof.source must not import rx_import_proof.target (deliberately violated)",
        "type": "forbidden",
        "source_modules": "rx_import_proof.source",
        "forbidden_modules": "rx_import_proof.target",
    }) is False


def test_a_direct_only_contract_still_catches_a_direct_import(tmp_path):
    # RED proof for the PS-8c pack-tier contract, which allows INDIRECT imports (the public tiers re-export
    # internals): with `allow_indirect_imports`, a DIRECT import must still be reported -- rag_wright.api really does
    # import rag_wright.capabilities directly.
    assert _proof(tmp_path, "rag_wright", {
        "name": "proof: rag_wright.api must not import rag_wright.capabilities directly (deliberately violated)",
        "type": "forbidden",
        "source_modules": "rag_wright.api",
        "forbidden_modules": "rag_wright.capabilities",
        "allow_indirect_imports": "true",
    }) is False
