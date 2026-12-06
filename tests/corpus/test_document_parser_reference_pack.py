"""RX-2 (ADR-0150): the reference pack's half of `test_content_items_reconstructs_the_enumerated_section_marker` --
the contracts pack's provision detector fires on the markers `content_items` restores. Leaves with the pack; the
marker restoration itself stays in the engine's tests/corpus/test_document_parser.py."""

from __future__ import annotations

from docling_core.types.doc.labels import DocItemLabel

from rag_wright.corpus.document_parser import content_items


# Helpers copied from the engine's test_document_parser.py so this file stands alone when it moves (RX-2).
class _Item:
    def __init__(self, label, text, prov=None):
        self.label = label
        self.text = text
        if prov is not None:
            self.prov = prov


class _FakeDoc:
    """Duck-typed DoclingDocument: export_to_markdown() + iterate_items() -> (item, level) + `.texts`."""

    def __init__(self, items, markdown="# Doc\n\nbody text"):
        self._items = items
        self._md = markdown
        # `.texts` is the text-family subset (what a `.texts`-only chunker would see; the coverage backstop reads it)
        self.texts = [it for it in items if isinstance(it, _Item)]

    def export_to_markdown(self, **_):
        return self._md

    def iterate_items(self, **_):
        return [(it, 0) for it in self._items]


class _ListItem:
    """Duck-typed docling ListItem (issue 0039): an ENUMERATED numbered provision keeps its number in `marker`
    and STRIPS it from `.text`."""

    def __init__(self, text, marker, enumerated=True):
        self.label = DocItemLabel.LIST_ITEM
        self.text = text
        self.marker = marker
        self.enumerated = enumerated


def test_content_items_reconstructs_the_enumerated_section_marker():
    # issue 0039: docling puts '1.1.' in `marker`, not `text`; content_items must reconstruct it so the section
    # number reaches the provision detector (else 0038 grouping degrades to chunk-level).
    from rag_wright.packs.contracts.spans.segment import starts_new_provision

    doc = _FakeDoc([
        _ListItem("\"API\" shall have the meaning given in the preamble.", marker="1.1."),
        _ListItem("The price shall be as set out on Exhibit C.", marker="4.1."),
    ])
    items = content_items(doc)
    texts = [it.text for it in items]
    assert texts[0].startswith("1.1. ") and texts[1].startswith("4.1. ")   # marker restored
    assert all(starts_new_provision(t) for t in texts)                      # detector now fires on each
