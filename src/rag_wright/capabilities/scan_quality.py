"""Issue 0009-GATE: the scan-quality gate.

Decide whether a scanned page's OCR is trustworthy, so the tiered OCR path can react: a DEGRADED page is
escalated to a VLM (which reads blurred/faded text by language context), and a genuinely UNREADABLE page is
flagged PARTIAL / needs-rescan rather than ingested as gibberish (the 0006-C / ENG-1 lossless principle applied
to OCR).

Signals (any subset; the strongest DEGRADED/UNREADABLE verdict wins):
  - `text_readability`  -- common-word hit rate of the OCR text. Garbage OCR ("upareaia aes jo sa ...") almost
    never hits common English words; real prose is dense with them. The strongest post-OCR signal, no dep.
  - `image_quality`     -- Laplacian variance (blur) + dark_frac (faint ink), pre-OCR, via OpenCV. Predicts an
    unreadable page before OCR is even run.
  - docling `confidence` -- the parser's own per-page `PageConfidenceScores` (0..1), when available.
  - agreement (GR-3a) -- a re-read (the VLM's) that matches the first read is legible whatever its vocabulary: the
    common-word rate calls a clean data sheet ('jersey, 180 gsm, 412 kPa') garbage.

A page with no ink at all (`ink_frac` ~0, no OCR text) is BLANK (PS-46): nothing to read, so it is neither
escalated (a VLM asked to transcribe an empty page invents a document) nor flagged needs-rescan.

Thresholds are the ones separated in the OCR benchmark (docs/eval/ocr_benchmark.md): clean/moderate scans read
at word-hit ~0.2-0.4, Laplacian 2440/549, dark_frac 0.03/0.028; the heavy scan that defeats all OCR sits at
word-hit ~0, Laplacian 54, dark_frac 0.003.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from enum import Enum

from pydantic import BaseModel

# validated thresholds (see docs/eval/ocr_benchmark.md)
_WORD_HIT_DEGRADED = 0.08       # readable text >> this; garbage OCR ~ 0
_LAPLACIAN_DEGRADED = 150.0     # heavy 54 (blur) vs moderate 549 / clean 2440
_DARK_FRAC_FAINT = 0.008        # heavy 0.003 (almost no ink) vs ~0.03 readable
_CONFIDENCE_DEGRADED = 0.5      # docling PageConfidenceScores below this -> distrust
_READS_AGREE = 0.9              # GR-3a: two reads of a page this similar (whitespace and case aside) are legible
_INK_FRAC_BLANK = 1e-4          # PS-46: pixels < 200 at 200 DPI. A blank page 0; the heavy (faint) scan ~0.08 and
#                                 the sparsest real fixture page 0.019, so faint ink is never read as blank.

# a small, dependency-free set of the most common English words -- their hit rate in OCR text cleanly separates
# real prose (dense with these) from OCR garbage (almost none). Deliberately generic, not domain-specific.
_COMMON_WORDS = frozenset((
    "the of and to a in that is was he for it with as his on be at by i this had not are but from or have an "
    "they which one you were her all she there would their we him been has when who will more no if out so said "
    "what up its about into than them can only other new some could time these two may then do first any my now "
    "such like our over me after also did many shall not any such under upon herein hereof any all each party "
    "parties agreement pursuant provided further including without between whether"
).split())


class ScanQuality(str, Enum):
    READABLE = "readable"        # trust the OCR text
    DEGRADED = "degraded"        # low-quality -> escalate to a VLM
    UNREADABLE = "unreadable"    # nothing recovered -> flag PARTIAL / needs-rescan
    BLANK = "blank"              # PS-46: no ink on the page -> nothing to read, escalate or rescan


class ScanAssessment(BaseModel):
    quality: ScanQuality
    reason: str
    word_hit_rate: float | None = None
    laplacian_var: float | None = None
    dark_frac: float | None = None
    ink_frac: float | None = None
    confidence: float | None = None


def text_readability(text: str) -> float:
    """Fraction of alphabetic OCR tokens that are common English words (0..1). ~0 for OCR garbage."""
    toks = re.findall(r"[A-Za-z]{2,}", (text or "").lower())
    if not toks:
        return 0.0
    return sum(t in _COMMON_WORDS for t in toks) / len(toks)


def image_quality(gray) -> dict:
    """Pre-OCR page metrics from a grayscale image (numpy 2-D uint8): Laplacian variance (blur; higher = sharper),
    dark_frac (fraction of ink-dark pixels; a faint/washed-out scan is near zero) and ink_frac (fraction of pixels
    with any visible ink, faint grey included; zero only on a blank page)."""
    import cv2
    import numpy as np

    g = np.asarray(gray)
    return {"laplacian_var": float(cv2.Laplacian(g, cv2.CV_64F).var()), "dark_frac": float((g < 128).mean()),
            "ink_frac": float((g < 200).mean())}


def assess_scan(text: str | None, *, laplacian_var: float | None = None, dark_frac: float | None = None,
                ink_frac: float | None = None, confidence: float | None = None) -> ScanAssessment:
    """Classify a page from whatever signals are available. A page with no OCR text and no ink is BLANK. Otherwise
    the strongest negative verdict wins; if nothing at all is recognised and no other signal is present, the page is
    UNREADABLE (a failed scan)."""
    whr = text_readability(text) if text is not None else None

    def _a(q: ScanQuality, reason: str) -> ScanAssessment:
        return ScanAssessment(quality=q, reason=reason, word_hit_rate=whr, laplacian_var=laplacian_var,
                              dark_frac=dark_frac, ink_frac=ink_frac, confidence=confidence)

    # BLANK (PS-46): no text and no ink -- nothing any OCR could recover, so nothing to escalate
    if not (text or "").strip() and ink_frac is not None and ink_frac <= _INK_FRAC_BLANK:
        return _a(ScanQuality.BLANK, f"no ink on the page (ink_frac {ink_frac:.6f})")

    # UNREADABLE: an empty/near-empty result with no positive evidence anywhere
    if text is not None and not (text or "").strip() and laplacian_var is None and confidence is None:
        return _a(ScanQuality.UNREADABLE, "no text recognised")

    # DEGRADED signals (escalate to a VLM)
    if whr is not None and (text or "").strip() and whr < _WORD_HIT_DEGRADED:
        return _a(ScanQuality.DEGRADED, f"low word-hit-rate {whr:.3f} (likely garbage OCR)")
    if laplacian_var is not None and laplacian_var < _LAPLACIAN_DEGRADED:
        return _a(ScanQuality.DEGRADED, f"blurry image (laplacian_var {laplacian_var:.0f})")
    if dark_frac is not None and dark_frac < _DARK_FRAC_FAINT:
        return _a(ScanQuality.DEGRADED, f"faint image (dark_frac {dark_frac:.3f})")
    if confidence is not None and confidence < _CONFIDENCE_DEGRADED:
        return _a(ScanQuality.DEGRADED, f"low OCR confidence {confidence:.2f}")

    return _a(ScanQuality.READABLE, "ok")


def _page_texts(doc) -> dict[int, str]:
    """Group a parsed document's text by page number (from each item's `prov[0].page_no`). Duck-typed on
    `iterate_items()` so it works on a real DoclingDocument or a hermetic fake."""
    pages: dict[int, list[str]] = {}
    for item, _level in doc.iterate_items():
        text = (getattr(item, "text", "") or "").strip()
        if not text:
            continue
        prov = getattr(item, "prov", None) or []
        pg = prov[0].page_no if prov else 1
        pages.setdefault(pg, []).append(text)
    return {pg: "\n".join(v) for pg, v in pages.items()}


def _reads_agree(a: str, b: str) -> bool:
    a, b = " ".join(a.lower().split()), " ".join(b.lower().split())
    if not a:
        return False
    m = SequenceMatcher(None, a, b, autojunk=False)  # cheap upper bounds first: ratio() is quadratic on a long page
    return m.real_quick_ratio() >= _READS_AGREE and m.quick_ratio() >= _READS_AGREE and m.ratio() >= _READS_AGREE


def assess_document(doc, *, page_images: dict | None = None, reference=None,
                    pages: list[int] | None = None) -> dict[int, ScanAssessment]:
    """Assess each page of a parsed document -> {page_no: ScanAssessment}. When `page_images` (a {page_no:
    grayscale numpy image} map) is given, the IMAGE metrics (blur/faintness) are folded in alongside the OCR
    text -- the strong signal that separates a degraded scan whose OCR is garbled-but-common-word (which a
    text-only gate misses) from a readable one. A page present only in the image map (no OCR text) is still
    assessed. Pass NO images to re-check VLM output (the image stays blurry after the VLM recovers the text), and
    the first read as `reference`: a page whose text agrees with the reference's is READABLE (GR-3a). `pages` limits
    the assessment to those pages."""
    page_images = page_images or {}
    texts = _page_texts(doc)
    reference_texts = _page_texts(reference) if reference is not None else {}
    out: dict[int, ScanAssessment] = {}
    for pg in sorted(set(texts) | set(page_images)):
        if pages is not None and pg not in pages:
            continue
        img = page_images.get(pg)
        metrics = image_quality(img) if img is not None else {}
        text = texts.get(pg, "")
        if _reads_agree(text, reference_texts.get(pg, "")):
            out[pg] = ScanAssessment(quality=ScanQuality.READABLE, reason="agrees with the first read",
                                     word_hit_rate=text_readability(text), **metrics)
        else:
            out[pg] = assess_scan(text, **metrics)
    return out


def register_scan_quality(registry) -> None:
    """0009-GATE: register `scan_quality` (function; page signals -> a readable/degraded/unreadable verdict)."""
    registry.register("scan_quality", contract=ScanAssessment, kind="function",
                      display_name="Scan-quality gate (route degraded scans to VLM; flag unreadable PARTIAL)")
