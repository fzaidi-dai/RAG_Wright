"""Secrets taken out of what a run leaves behind: its record, and its traces.

Three ways to know one: it is the value of one of this process's own settings (an environment variable named as a key, a
token, a secret or a password), it is written the way a known kind is, or it is the value of a field named as one. A
secret of no known kind, in plain words, is not found, and nothing looks inside an image.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

REDACTED = "[REDACTED]"

#: An environment variable whose value is a secret, and the shortest value that is not an ordinary word or number.
_SETTING = re.compile(r"(?:^|_)(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)$", re.IGNORECASE)
_SHORTEST = 8

_FIELD = (r"(?:\w{0,60}_)?(?:password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
          r"id[_-]?token|client[_-]?secret|secret[_-]?key|private[_-]?key|secret[_-]?access[_-]?key|authorization)")
_NAMED = re.compile(_FIELD, re.IGNORECASE)

#: Each kind, and what is kept of it. **Every repeat that may fail is bounded, or can begin only once in a word**: a tool's
#: reply is anybody's text, and one written to make a pattern start again at every letter would stop the run.
_KINDS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(pattern, flags), kept) for pattern, flags, kept in (
    (r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|\Z)", re.DOTALL, REDACTED),
    # as JSON writes it, itself inside a JSON string or not
    (rf"((?P<q>\\{{0,8}}[\"']){_FIELD}(?P=q)\s{{0,9}}:\s{{0,9}}(?P=q)).*?(?<!\\)(?P=q)", re.IGNORECASE,
     rf"\1{REDACTED}\g<q>"),
    (rf"\b({_FIELD}=[\"']?)[^\s\"'&,;)]{{6,}}", re.IGNORECASE, rf"\1{REDACTED}"),
    (r"([?&](?:sig|signature|x-amz-signature|x-goog-signature|token|key)=)[^\s&\"']+", re.IGNORECASE, rf"\1{REDACTED}"),
    (r"\b(authorization\s?[:=]\s?(?:\w{1,20}\s)?|bearer\s(?=\S{0,100}\d))[\w.~+/=-]{12,}", re.IGNORECASE,
     rf"\1{REDACTED}"),
    (r"(\b[a-z][a-z0-9+.-]{0,20}://[^\s/:@]{0,200}:)[^\s/@]{1,500}(?=@)", re.IGNORECASE, rf"\1{REDACTED}"),
    # not only at the start of a word: one may follow other text with nothing between
    (r"(?:(?:\bsk-|sk-(?:or|ant|proj|lf)-)(?=[\w-]{0,200}\d)[\w-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{20,}|(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
     r"AIza[\w-]{30,}|xox[abeprs]-[\w-]{10,}|hf_[A-Za-z0-9]{30,}|(?<![\w-])eyJ[\w-]{10,}\.[\w-]+\.[\w-]+)", 0, REDACTED),
))


def _as_written(value: str) -> set[str]:
    """A setting's value as a run may hold it: as it is, inside JSON once or twice, and in a URL."""
    forms = {value, quote(value, safe="")}
    for ascii_only in (True, False):
        once = json.dumps(value, ensure_ascii=ascii_only)[1:-1]
        forms |= {once, json.dumps(once, ensure_ascii=ascii_only)[1:-1]}
    return forms


_products_own: tuple[re.Pattern[str], ...] = ()


def register_secret_patterns(patterns: Iterable[str]) -> None:
    """The product's own kinds of secret, as regular expressions, in place of those registered before. They are taken
    out of every run record and every trace, beside the kinds the engine knows."""
    global _products_own
    _products_own = tuple(re.compile(pattern) for pattern in patterns)


class Redaction:
    """Takes the secrets out of a text, or out of every text in a JSON value: this process's own settings as they are
    now, the product's own kinds, and the kinds known here."""

    def __init__(self) -> None:
        own = {form for name, value in os.environ.items() if _SETTING.search(name) and len(value) >= _SHORTEST
               for form in _as_written(value)}
        self._own = re.compile("|".join(map(re.escape, sorted(own, key=len, reverse=True)))) if own else None
        self._extra = _products_own

    def __call__(self, text: str) -> str:
        if self._own is not None:
            text = self._own.sub(REDACTED, text)
        for pattern in self._extra:
            text = pattern.sub(REDACTED, text)
        for pattern, kept in _KINDS:
            text = pattern.sub(kept, text)
        return text

    def of(self, value: Any) -> Any:
        if isinstance(value, str):
            return self(value)
        if isinstance(value, list):
            return [self.of(held) for held in value]
        if isinstance(value, dict):
            return {self(name): REDACTED if isinstance(held, str) and held and _NAMED.fullmatch(name) else self.of(held)
                    for name, held in value.items()}
        return value
