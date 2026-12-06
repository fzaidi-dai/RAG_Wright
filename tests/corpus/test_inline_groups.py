"""RX-1b: a paragraph Docling splits into an inline group is ONE content item.

Docling's Markdown, Word and HTML readers put a paragraph with a soft line break or a formatted run (**bold**,
*italic*, a link) into an inline group, one text item per run. The engine read each run as its own content item,
so a hard-wrapped sentence became two spans and "A **bold** word" became three. Found by RX-1's live quickstart.
"""
from __future__ import annotations

from rag_wright.corpus.document_parser import content_items
from rag_wright.pack_sdk import parse_docling_bytes

_MD = b"""# Summer quality report

The supplier will repeat the tensile test on B-2002 within ten working
days, and the batch is released only if the retest reaches 400.

A **bold** word, a *styled* phrase, and [a link](https://example.org) (in brackets).

Second paragraph.

- an item that is
  wrapped
- a short item

1. a numbered item that is
   wrapped
"""


def _texts(data: bytes = _MD, name: str = "report.md") -> list[tuple[str, str]]:
    return [(str(i.label), i.text) for i in content_items(parse_docling_bytes(name, data)) if i.text.strip()]


def test_a_soft_wrapped_paragraph_is_one_item():
    texts = [t for _, t in _texts()]
    assert ("The supplier will repeat the tensile test on B-2002 within ten working days, and the batch is released "
            "only if the retest reaches 400.") in texts


def test_formatted_runs_stay_in_their_paragraph_with_natural_spacing():
    texts = [t for _, t in _texts()]
    assert "A bold word, a styled phrase, and a link (in brackets)." in texts


def test_separate_paragraphs_stay_separate():
    texts = [t for _, t in _texts()]
    assert "Second paragraph." in texts
    assert not any("400." in t and "bold" in t for t in texts)


def test_a_wrapped_list_item_is_one_list_item():
    """Docling's Markdown reader records no marker for a numbered item (unwrapped or not), so none is expected."""
    items = _texts()
    assert ("list_item", "an item that is wrapped") in items
    assert ("list_item", "a short item") in items
    assert ("list_item", "a numbered item that is wrapped") in items
    assert not any(t == "wrapped" for _, t in items)


def test_every_text_item_is_still_covered():
    """The no-silent-loss guarantee holds: every word of the source survives the merge."""
    joined = " ".join(t for _, t in _texts())
    for word in ("Summer", "B-2002", "400.", "bold", "styled", "link", "brackets", "Second", "short", "numbered"):
        assert word in joined, word


def test_a_word_paragraph_with_formatted_runs_is_one_item():
    import io

    import docx

    document = docx.Document()
    paragraph = document.add_paragraph("A ")
    paragraph.add_run("bold").bold = True
    paragraph.add_run(" word, and ")
    paragraph.add_run("more").italic = True
    paragraph.add_run(".")
    document.add_paragraph("Second paragraph.")
    buffer = io.BytesIO()
    document.save(buffer)
    assert _texts(buffer.getvalue(), "report.docx") == [("text", "A bold word, and more."),
                                                        ("text", "Second paragraph.")]
