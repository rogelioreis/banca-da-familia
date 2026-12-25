from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from core.parser import parse_soma_kg

ALIASES_PRODUTOS: dict[str, str] = {
    "saramonete": "MERLO",
    "saramonete vermelho": "MERLO",
    "merlo": "MERLO",
    "camarao cinza g s cabeca": "Camarão Cinza G. S/ Cabeça",
    "camarao cinza m limpo": "Camarão Cinza M. Limpo",
    "siri desfiado": "Siri Desfiado (Band. 500g)",
    "file de tilapia": "Filé de Tilápia (500g)",
}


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


def _normalizar(texto: str) -> str:
    txt = unicodedata.normalize("NFKD", texto.strip().lower())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"[^a-z0-9/ ]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _detectar_delimitador(texto: str) -> str:
    primeira = next((ln for ln in texto.splitlines() if ln.strip()), "")
    if "\t" in primeira:
        return "\t"
    if ";" in primeira:
        return ";"
    return ","


def _parse_moeda_br(valor: str) -> float:
    limpo = valor.replace("R$", "").replace("r$", "").strip()
    if not limpo:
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
    mapa_norm = {_normalizar(str(p["nome"])): p for p in produtos}

    if norm in mapa_norm:
        p = mapa_norm[norm]
        return int(p["id"]), str(p["nome"]), "ok", ""

    alias_alvo = ALIASES_PRODUTOS.get(norm)
    if alias_alvo and _normalizar(alias_alvo) in mapa_norm:
        p = mapa_norm[_normalizar(alias_alvo)]
        return int(p["id"]), str(p["nome"]), "sugestao", f"Apelido -> {p['nome']}"

    melhor_p = None
    melhor_score = 0.0
    for p in produtos:
        score = SequenceMatcher(None, norm, _normalizar(str(p["nome"]))).ratio()
        if score > melhor_score:
            melhor_score = score
            melhor_p = p

    if melhor_p is not None and melhor_score >= 0.82:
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
        try:
            ida_kg = parse_soma_kg(cols[1])
            volta_kg = parse_soma_kg(cols[2])
            custo_unit = _parse_moeda_br(cols[3])
            venda_unit = _parse_moeda_br(cols[4])
        except Exception as exc:
            resultados.append(
                LinhaImportada(
                    linha_num=idx,
                    nome_origem=nome_orig,
                    produto_id=None,
                    produto_nome=nome_orig,
                    ida_kg=0.0,
                    volta_kg=0.0,
                    custo_unit=0.0,
                    venda_unit=0.0,
                    status="erro",
                    mensagem=f"Valor inválido: {exc}",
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
            )
        )

    return resultados


def gerar_csv_modelo(produtos_db: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["produto", "ida", "volta", "custo", "venda"])
    for p in produtos_db:
        writer.writerow([p["nome"], "0", "0", f"{float(p['custo_padrao']):.2f}".replace(".", ","), f"{float(p['venda_padrao']):.2f}".replace(".", ",")])
    return buf.getvalue()