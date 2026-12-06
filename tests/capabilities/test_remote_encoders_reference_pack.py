"""The reference pack's remote classifier tests, moved out of test_remote_encoders.py (RX-2, ADR-0150): the
contracts pack's `RemoteLegalBertClassifier` and its query seam leave the engine with the pack. Hermetic -- injected
`post`, no network."""

from __future__ import annotations

from rag_wright.capabilities.remote_encoders import stack_url
from rag_wright.packs.contracts.spans.legalbert_classifier import (  # the reference pack's query-side classifier (ING-8b)
    RemoteLegalBertClassifier,
    query_classifier,
)

_URL = "https://stack.modal.run"


def _recorder(response):
    calls = []

    def post(url, payload, timeout=120):
        calls.append((url, payload))
        return response

    return post, calls


def test_classifier_classify_and_topk():
    post, calls = _recorder({"labels": ["Governing Law"], "topk": [["Governing Law", "Cap On Liability"]]})
    clf = RemoteLegalBertClassifier(_URL, post=post)
    assert clf.classify(["q"]) == ["Governing Law"]
    assert clf.classify_topk(["q"], k=2) == [["Governing Law", "Cap On Liability"]]
    assert calls[0] == (_URL + "/classify", {"texts": ["q"]})
    assert calls[1] == (_URL + "/classify", {"texts": ["q"], "k": 2})


def test_classifier_empty_input_is_empty_output_no_call():
    post, calls = _recorder({})
    clf = RemoteLegalBertClassifier(_URL, post=post)
    assert clf.classify([]) == [] and clf.classify_topk([]) == []
    assert calls == []  # no network for empty input


def test_query_classifier_selects_remote_when_stack_url_set(monkeypatch):
    # split from the engine's test_query_seams_select_remote_when_stack_url_set: the classifier half of that test
    monkeypatch.setenv("STACK_URL", _URL)
    assert stack_url() == _URL
    assert isinstance(query_classifier(), RemoteLegalBertClassifier)
