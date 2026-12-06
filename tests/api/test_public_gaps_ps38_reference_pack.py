"""PS-38: the public-surface gaps a new product hits, closed (engine gaps G12, G14, G22, G23).

The reference pack, the worked example products copy, reads no private workspace attribute."""
from __future__ import annotations

import ast
from pathlib import Path

import rag_wright.packs


def test_the_reference_pack_reads_no_private_workspace_attribute():
    root = Path(rag_wright.packs.__file__).resolve().parent  # wherever the pack is installed, not the engine's tree
    files = sorted(root.rglob("*.py"))
    assert files, root  # an empty scan would pass with nothing checked
    offenders = []
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Attribute) and node.attr in {"_store", "_embedder", "_config", "_corpus"}
                    and isinstance(node.value, ast.Name) and node.value.id in {"resources", "ws", "handle"}):
                offenders.append(f"{path.relative_to(root)}:{node.lineno} {node.value.id}.{node.attr}")
    assert offenders == []
