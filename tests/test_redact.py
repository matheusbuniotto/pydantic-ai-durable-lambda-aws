"""Redação de segredos no viewer."""
from __future__ import annotations

from ui import redact


def test_redact_strings() -> None:
    cases = {
        "dapi": "token dapi0123456789abcdef0123456789abcd ok",
        "bearer": "Authorization: Bearer abc.def-ghi_1234567890",
    }
    for v in cases.values():
        out = redact(v)
        assert "0123456789abcdef" not in out
        assert "abc.def" not in out


def test_redact_dict() -> None:
    d = redact(
        {
            "token": "x1y2z3w4v5",
            "nested": {"api_key": "abcdef123456", "ok": "texto normal"},
            "lista": ["Bearer zzzzzzzzzzzz"],
        }
    )
    assert "x1y2z3" not in str(d)
    assert "abcdef123456" not in str(d)
    assert d["nested"]["ok"] == "texto normal"