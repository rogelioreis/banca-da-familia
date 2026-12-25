from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ResumoFechamento:
    total_ida_kg: float
    total_volta_kg: float
    total_vendido_kg: float
    total_bruto: float
    total_custo_itens: float
    lucro_bruto_itens: float
    margem_itens_pct: float
    estoque_volta_estimado: float
    taxa_cartao_valor: float
    total_mao_de_obra: float
    total_combustivel: float
    total_gelo: float
    total_despesas: float
    caixa_real: float
    diferenca_caixa: float
    lucro_aparente: float
    lucro_real: float
    soma_reparticao_pct: float
    reparticoes_calculadas: list[dict[str, float | str]]
    alertas_itens: list[str]


def calcular_itens(itens: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    calculados: list[dict[str, Any]] = []
    alertas: list[str] = []

    for item in itens:
        ida = float(item.get("ida_kg", 0.0) or 0.0)
        volta = float(item.get("volta_kg", 0.0) or 0.0)
        custo = float(item.get("custo_unit", 0.0) or 0.0)
        venda = float(item.get("venda_unit", 0.0) or 0.0)
        nome = str(item.get("produto_nome", "Produto"))

        if volta > ida + 1e-9:
            alertas.append(f"{nome}: Volta ({volta:.2f} kg) maior que Ida ({ida:.2f} kg).")

        vendido = round(ida - volta, 3)
        bruto = round(vendido * venda, 2)
        custo_total = round(vendido * custo, 2)
        lucro_item = round(bruto - custo_total, 2)
        margem_pct = round((lucro_item / bruto) * 100.0, 2) if bruto > 0 else 0.0
        volta_est = round(volta * custo, 2)

        row = dict(item)
        row.update(
            {
                "ida_kg": round(ida, 3),
                "volta_kg": round(volta, 3),
                "vendido_kg": vendido,
                "custo_unit": round(custo, 2),
                "venda_unit": round(venda, 2),
                "total_bruto": bruto,
                "soma_custos": custo_total,
                "lucro_item": lucro_item,
                "margem_pct": margem_pct,
                "volta_estimada_rs": volta_est,
                "ativo_no_dia": (ida > 0 or volta > 0 or abs(vendido) > 0),
            }
        )
        calculados.append(row)

    return calculados, alertas


def calcular_fechamento(
    cabecalho: dict[str, Any],
    itens: list[dict[str, Any]],
    mao_de_obra: list[dict[str, Any]],
    reparticoes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], ResumoFechamento]:
    itens_calc, alertas = calcular_itens(itens)

    total_ida = round(sum(i["ida_kg"] for i in itens_calc), 3)
    total_volta = round(sum(i["volta_kg"] for i in itens_calc), 3)
    total_vendido = round(sum(i["vendido_kg"] for i in itens_calc), 3)
    total_bruto = round(sum(i["total_bruto"] for i in itens_calc), 2)
    total_custo_itens = round(sum(i["soma_custos"] for i in itens_calc), 2)
    lucro_bruto_itens = round(total_bruto - total_custo_itens, 2)
    margem_itens_pct = round((lucro_bruto_itens / total_bruto) * 100.0, 2) if total_bruto > 0 else 0.0
    estoque_volta_est = round(sum(i["volta_estimada_rs"] for i in itens_calc), 2)

    entrada_cartao = float(cabecalho.get("entrada_cartao", 0.0) or 0.0)
    entrada_dinheiro = float(cabecalho.get("entrada_dinheiro", 0.0) or 0.0)
    entrada_pix = float(cabecalho.get("entrada_pix", 0.0) or 0.0)
    entrada_acertos = float(cabecalho.get("entrada_acertos", 0.0) or 0.0)
    taxa_cartao_pct = float(cabecalho.get("taxa_cartao_pct", 0.0) or 0.0)

    taxa_cartao_valor = round(entrada_cartao * (taxa_cartao_pct / 100.0), 2)
    caixa_real = round(entrada_cartao + entrada_dinheiro + entrada_pix + entrada_acertos, 2)
    diferenca_caixa = round(caixa_real - total_bruto, 2)

    total_mao_de_obra = round(
        sum(
            int(m.get("quantidade", 1) or 1) * float(m.get("valor", 0.0) or 0.0)
            for m in mao_de_obra
        ),
        2,
    )
    total_combustivel = round(
        float(cabecalho.get("comb_qtd", 0.0) or 0.0) * float(cabecalho.get("comb_valor_unit", 0.0) or 0.0),
        2,
    )
    total_gelo = round(
        float(cabecalho.get("gelo_qtd", 0.0) or 0.0) * float(cabecalho.get("gelo_valor_unit", 0.0) or 0.0),
        2,
    )
    desp_embalagem = round(float(cabecalho.get("desp_embalagem", 0.0) or 0.0), 2)
    desp_almoco = round(float(cabecalho.get("desp_almoco", 0.0) or 0.0), 2)
    desp_outros = round(float(cabecalho.get("desp_outros", 0.0) or 0.0), 2)

    total_despesas = round(
        taxa_cartao_valor
        + total_mao_de_obra
        + total_combustivel
        + total_gelo
        + desp_embalagem
        + desp_almoco
        + desp_outros,
        2,
    )

    lucro_aparente = round(lucro_bruto_itens - total_despesas, 2)
    lucro_real = round(lucro_aparente + diferenca_caixa, 2)

    base_partilha = max(lucro_real, 0.0)
    soma_rep_pct = round(sum(float(r.get("percentual", 0.0) or 0.0) for r in reparticoes), 2)
    rep_calc: list[dict[str, float | str]] = []
    for r in reparticoes:
        pct = float(r.get("percentual", 0.0) or 0.0)
        rep_calc.append(
            {
                "destino": str(r.get("destino", "Sócio")).strip() or "Sócio",
                "percentual": round(pct, 2),
                "valor": round(base_partilha * (pct / 100.0), 2),
            }
        )

    resumo = ResumoFechamento(
        total_ida_kg=total_ida,
        total_volta_kg=total_volta,
        total_vendido_kg=total_vendido,
        total_bruto=total_bruto,
        total_custo_itens=total_custo_itens,
        lucro_bruto_itens=lucro_bruto_itens,
        margem_itens_pct=margem_itens_pct,
        estoque_volta_estimado=estoque_volta_est,
        taxa_cartao_valor=taxa_cartao_valor,
        total_mao_de_obra=total_mao_de_obra,
        total_combustivel=total_combustivel,
        total_gelo=total_gelo,
        total_despesas=total_despesas,
        caixa_real=caixa_real,
        diferenca_caixa=diferenca_caixa,
        lucro_aparente=lucro_aparente,
        lucro_real=lucro_real,
        soma_reparticao_pct=soma_rep_pct,
        reparticoes_calculadas=rep_calc,
        alertas_itens=alertas,
    )
    return itens_calc, resumo