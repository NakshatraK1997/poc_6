"""Detects numbers that look like financial figures in narrative text (agent-design.md section 7).

Figures must reach the reader only through {{placeholders}} that the backend fills from engine results.
Allowed without a placeholder: years (1900-2100) and small counts (0-99) that carry no % or currency.
"""
from __future__ import annotations

import re

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")
_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)")
_SYMBOLS = "$€£¥₹"
_RESULT_CLAIM = re.compile(r"\b(roi|payback|npv|net benefit|total costs?|total benefits?|return on investment)\b[^.\n]{0,40}\d", re.IGNORECASE)


def placeholders_in(text: str) -> list[str]:
    return [m.group(1) for m in PLACEHOLDER.finditer(text)]


def strip_placeholders(text: str) -> str:
    return PLACEHOLDER.sub(" ", text)


def find_literal_figures(text: str, currency: str | None = None) -> list[str]:
    """Return the offending snippets (empty = clean)."""
    t = strip_placeholders(text)
    bad: list[str] = []
    for m in _NUMBER.finditer(t):
        raw = m.group(1).rstrip(",")
        before, after = t[max(0, m.start() - 4):m.start()], t[m.end():m.end() + 12]
        pct = re.match(r"\s*(%|percent|per cent)", after, re.IGNORECASE) is not None
        cur = any(s in before[-2:] or after[:2].strip().startswith(s) for s in _SYMBOLS)
        if currency and (re.search(rf"{currency}\s*$", before, re.IGNORECASE) or re.match(rf"\s*{currency}\b", after, re.IGNORECASE)):
            cur = True
        if pct or cur:
            bad.append(m.group(0))
        elif "," in raw or "." in raw:
            bad.append(m.group(0))
        elif re.fullmatch(r"(19|20)\d\d", raw):
            continue
        elif int(raw) >= 100:
            bad.append(m.group(0))
    return bad


def find_result_claims(text: str) -> list[str]:
    """Numbers presented as results (ROI, payback, NPV, totals) - forbidden in every agent except through placeholders."""
    return [m.group(0) for m in _RESULT_CLAIM.finditer(strip_placeholders(text))]
