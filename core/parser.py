from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[+-]?\s*\d+(?:\.\d+)?")
_PAREN_SIGN_RE = re.compile(r"\(\s*([+-])\s*([^)]+)\s*\)")


def normalizar_expressao_kg(raw: object) -> str:
    """Normaliza expressões de kg para soma/subtração simples com vírgula decimal."""
    if raw is None:
        return "0"
    if isinstance(raw, (int, float)):
        return str(raw).replace(".", ",")

    texto = str(raw).strip()
    if not texto:
        return "0"

    texto = _PAREN_SIGN_RE.sub(r"\1\2", texto)
    texto = texto.replace("(", "").replace(")", "").replace(" ", "")
    return texto or "0"


def parse_soma_kg(raw: object) -> float:
    """Aceita números ou expressões simples de soma/subtração tipo '23.1+34' ou '1,8 + 40 - 2'."""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return round(float(raw), 3)

    texto = normalizar_expressao_kg(raw).replace(",", ".")
    if texto in {"0", ""}:
        return 0.0

    compacto = re.sub(r"\s+", "", texto)
    tokens = _TOKEN_RE.findall(compacto)
    if not tokens or "".join(t.replace(" ", "") for t in tokens) != compacto:
        raise ValueError(f"Expressão inválida em kg: '{raw}'")

    total = 0.0
    for tok in tokens:
        total += float(tok.replace(" ", ""))
    return round(total, 3)