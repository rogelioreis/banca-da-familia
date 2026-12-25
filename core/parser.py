from __future__ import annotations

import re

_EXPR_RE = re.compile(r"^[0-9+\-.,\s]+$")


def parse_soma_kg(raw: object) -> float:
    """Aceita números ou expressões simples de soma/subtração tipo '23.1+34' ou '1,8 + 40'."""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)

    texto = str(raw).strip().replace(",", ".")
    if not texto:
        return 0.0

    if not _EXPR_RE.match(texto):
        raise ValueError(f"Expressão inválida em kg: '{raw}'")

    total = 0.0
    tokens = re.findall(r"[+-]?\s*\d+(?:\.\d+)?", texto)
    if not tokens:
        raise ValueError(f"Não foi possível interpretar kg: '{raw}'")

    for tok in tokens:
        total += float(tok.replace(" ", ""))
    return round(total, 3)