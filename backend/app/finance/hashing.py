"""input_hash: SHA-256 of canonical JSON (sorted keys, Decimals as normalised strings, items sorted by id)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import fields, is_dataclass
from decimal import Decimal

from app.finance.money import canonical
from app.finance.types import EngineInput


def _plain(obj):
    if isinstance(obj, Decimal):
        return canonical(obj)
    if isinstance(obj, float):
        raise TypeError("float is not allowed in the financial engine")
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _plain(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {str(k): _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    return obj


def canonical_json(inp: EngineInput) -> str:
    data = _plain(inp)
    data["cost_items"].sort(key=lambda x: x["id"])
    data["benefit_items"].sort(key=lambda x: x["id"])
    data["scenarios"].sort(key=lambda x: (x["kind"], x["name"]))
    for s in data["scenarios"]:
        s["adjustments"].sort(key=lambda a: json.dumps(a, sort_keys=True))
    if data["sensitivity"]["drivers"] is not None:
        data["sensitivity"]["drivers"].sort(key=lambda d: json.dumps(d, sort_keys=True))
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def input_hash(inp: EngineInput) -> str:
    return hashlib.sha256(canonical_json(inp).encode("utf-8")).hexdigest()
