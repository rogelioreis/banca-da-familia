from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from core.parser import parse_soma_kg


@dataclass
class LinhaImportada:
    linha_num: int
    nome_origem: str
    produto_id: int | None
    produto_nome: str
    ida_kg: float
    volta_kg: float
    custo_unit: float
    venda_unit: float
    status: str  # "ok" | "sugestao" | "nao_encontrado" | "erro"
    mensagem: str = ""
    expr_ida: str = ""
    expr_volta: str = ""


def _normalizar(texto: str) -> str:
    txt = unicodedata.normalize("NFKD", texto.strip().lower())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"[^a-z0-9/ ]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _tokens_ordenados(texto: str) -> str:
    return " ".join(sorted(_normalizar(texto).split()))


def _detectar_delimitador(texto: str) -> str:
    primeira = next((ln for ln in texto.splitlines() if ln.strip()), "")
    if "\t" in primeira:
        return "\t"
    if ";" in primeira:
        return ";"
    return ","


def _normalizar_expressao_kg(valor: str) -> str:
    txt = str(valor or "").strip()
    if not txt:
        return "0"
    # Converte (-4) -> -4 e (+20) -> +20
    txt = re.sub(r"\(\s*([+-])\s*([^)]+)\s*\)", r"\1\2", txt)
    txt = txt.replace("(", "").replace(")", "").replace(" ", "")
    return txt or "0"


def _parse_expressao_segura(valor: str) -> tuple[str, float, str | None]:
    expr = _normalizar_expressao_kg(valor)
    if expr.upper() == "ERRO":
        return expr, 0.0, "Marcado como ERRO no CSV"
    try:
        return expr, float(parse_soma_kg(expr)), None
    except Exception as exc:
        return expr, 0.0, f"Expressão inválida '{expr}': {exc}"


def _parse_moeda_br(valor: str) -> float:
    limpo = str(valor or "").replace("R$", "").replace("r$", "").strip()
    if not limpo or limpo.upper() == "ERRO":
        return 0.0
    if "," in limpo and "." in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")
    return float(limpo)


def _casar_produto(
    nome_origem: str,
    produtos: list[dict[str, Any]],
) -> tuple[int | None, str, str, str]:
    norm = _normalizar(nome_origem)
    tokens_orig = _tokens_ordenados(nome_origem)
    mapa_norm = {_normalizar(str(p["nome"])): p for p in produtos}
    mapa_tokens = {_tokens_ordenados(str(p["nome"])): p for p in produtos}

    if norm in mapa_norm:
        p = mapa_norm[norm]
        return int(p["id"]), str(p["nome"]), "ok", ""

    if tokens_orig and tokens_orig in mapa_tokens:
        p = mapa_tokens[tokens_orig]
        return int(p["id"]), str(p["nome"]), "sugestao", f"Mesmos termos -> {p['nome']}"

    melhor_p = None
    melhor_score = 0.0
    for p in produtos:
        p_nome = str(p["nome"])
        score_raw = SequenceMatcher(None, norm, _normalizar(p_nome)).ratio()
        score_tok = SequenceMatcher(None, tokens_orig, _tokens_ordenados(p_nome)).ratio()
        score = max(score_raw, score_tok)
        if score > melhor_score:
            melhor_score = score
            melhor_p = p

    if melhor_p is not None and melhor_score >= 0.72:
        return (
            int(melhor_p["id"]),
            str(melhor_p["nome"]),
            "sugestao",
            f"Similaridade {melhor_score:.0%} com '{nome_origem}'",
        )

    return None, nome_origem, "nao_encontrado", "Produto não cadastrado na grade"


def parsear_csv_produtos(
    conteudo: str,
    produtos_db: list[dict[str, Any]],
    ignorar_sem_movimento: bool = False,
) -> list[LinhaImportada]:
    texto = conteudo.strip()
    if not texto:
        return []

    delim = _detectar_delimitador(texto)
    reader = csv.reader(io.StringIO(texto), delimiter=delim)
    linhas = [ln for ln in reader if any(cell.strip() for cell in ln)]
    if not linhas:
        return []

    inicio = 0
    cab = [_normalizar(c) for c in linhas[0]]
    if cab and cab[0] in {"produto", "item", "nome", "descricao"}:
        inicio = 1

    resultados: list[LinhaImportada] = []
    for idx, cols in enumerate(linhas[inicio:], start=inicio + 1):
        if len(cols) < 5:
            resultados.append(
                LinhaImportada(
                    linha_num=idx,
                    nome_origem=" | ".join(cols),
                    produto_id=None,
                    produto_nome=" | ".join(cols),
                    ida_kg=0.0,
                    volta_kg=0.0,
                    custo_unit=0.0,
                    venda_unit=0.0,
                    status="erro",
                    mensagem="Esperado: produto;ida;volta;custo;venda",
                )
            )
            continue

        nome_orig = cols[0].strip()
        expr_ida, ida_kg, erro_ida = _parse_expressao_segura(cols[1])
        expr_volta, volta_kg, erro_volta = _parse_expressao_segura(cols[2])

        try:
            custo_unit = _parse_moeda_br(cols[3])
            venda_unit = _parse_moeda_br(cols[4])
            erro_preco = None
        except Exception as exc:
            custo_unit, venda_unit = 0.0, 0.0
            erro_preco = f"Preço inválido: {exc}"

        if ignorar_sem_movimento and not erro_ida and not erro_volta and ida_kg == 0.0 and volta_kg == 0.0:
            continue

        if nome_orig.upper() == "ERRO" or erro_ida or erro_volta or erro_preco:
            msgs = [m for m in (erro_ida, erro_volta, erro_preco) if m]
            if nome_orig.upper() == "ERRO":
                msgs.insert(0, "Produto ilegível no CSV")
            pid, pnome, _, _ = (
                _casar_produto(nome_orig, produtos_db)
                if nome_orig.upper() != "ERRO"
                else (None, nome_orig, "erro", "")
            )
            resultados.append(
                LinhaImportada(
                    linha_num=idx,
                    nome_origem=nome_orig,
                    produto_id=pid,
                    produto_nome=pnome,
                    ida_kg=ida_kg,
                    volta_kg=volta_kg,
                    custo_unit=custo_unit,
                    venda_unit=venda_unit,
                    status="erro",
                    mensagem=" | ".join(msgs),
                    expr_ida=expr_ida,
                    expr_volta=expr_volta,
                )
            )
            continue

        pid, pnome, status, msg = _casar_produto(nome_orig, produtos_db)
        if status == "ok" and venda_unit > 0 and custo_unit > venda_unit:
            msg = "Atenção: custo maior que venda"

        resultados.append(
            LinhaImportada(
                linha_num=idx,
                nome_origem=nome_orig,
                produto_id=pid,
                produto_nome=pnome,
                ida_kg=ida_kg,
                volta_kg=volta_kg,
                custo_unit=custo_unit,
                venda_unit=venda_unit,
                status=status,
                mensagem=msg,
                expr_ida=expr_ida,
                expr_volta=expr_volta,
            )
        )

    return resultados


def gerar_csv_modelo(produtos_db: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["produto", "ida", "volta", "custo", "venda"])
    for p in produtos_db:
        writer.writerow([
            p["nome"],
            "0",
            "0",
            f"{float(p['custo_padrao']):.2f}".replace(".", ","),
            f"{float(p['venda_padrao']):.2f}".replace(".", ","),
        ])
    return buf.getvalue()