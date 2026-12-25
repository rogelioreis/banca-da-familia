from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from db.repository import excluir_fechamento, list_locais, listar_fechamentos


def _brl(val: float) -> str:
    s = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def _fmt_data_br(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(str(iso_str)).strftime("%d/%m/%Y")
    except Exception:
        return str(iso_str)


def _caixa_registro(r: dict[str, Any]) -> float:
    return round(
        float(r.get("entrada_cartao", 0.0) or 0.0)
        + float(r.get("entrada_dinheiro", 0.0) or 0.0)
        + float(r.get("entrada_pix", 0.0) or 0.0)
        + float(r.get("entrada_acertos", 0.0) or 0.0),
        2,
    )


def _rotulo_fechamento(r: dict[str, Any]) -> str:
    local = str(r.get("local_nome", "Local"))
    ini = _fmt_data_br(str(r.get("data_inicio", "")))
    fim = _fmt_data_br(str(r.get("data_fim", "")))
    periodo = ini if ini == fim else f"{ini} a {fim}"
    status = str(r.get("status", "rascunho")).upper()
    caixa = _brl(_caixa_registro(r))
    fid = int(r["id"])
    return f"{local} — {periodo} [{status}] · {caixa} (#{fid})"


def render_tab_historico() -> None:
    locais = list_locais()
    opcoes_local = {"Todos os locais": None} | {str(l["nome"]): int(l["id"]) for l in locais}

    f1, f2, f3 = st.columns([1.5, 1.1, 1.8])
    filtro_local = f1.selectbox("Local / Ponto", list(opcoes_local.keys()), key="hist_local")
    filtro_status = f2.selectbox("Status", ["Todos", "fechado", "rascunho"], key="hist_status")
    busca = f3.text_input(
        "Buscar",
        placeholder="Ex.: Praia do Canto, 17/12/2026, #12...",
        key="hist_busca",
    ).strip().lower()

    registros = listar_fechamentos(opcoes_local[filtro_local])
    if not registros:
        st.info("Nenhum fechamento salvo ainda.")
        return

    if filtro_status != "Todos":
        registros = [r for r in registros if str(r.get("status", "")).lower() == filtro_status]

    if busca:
        filtrados: list[dict[str, Any]] = []
        for r in registros:
            alvo = (
                f"#{r['id']} {r.get('local_nome', '')} "
                f"{r.get('data_inicio', '')} {r.get('data_fim', '')} "
                f"{_fmt_data_br(str(r.get('data_inicio', '')))} {_fmt_data_br(str(r.get('data_fim', '')))} "
                f"{r.get('status', '')}"
            ).lower()
            if busca in alvo:
                filtrados.append(r)
        registros = filtrados

    if not registros:
        st.warning("Nenhum fechamento corresponde aos filtros atuais.")
        return

    total_caixa = sum(_caixa_registro(r) for r in registros)
    qtd_fechados = sum(1 for r in registros if str(r.get("status", "")).lower() == "fechado")
    qtd_rascunho = len(registros) - qtd_fechados

    m1, m2, m3 = st.columns(3)
    m1.metric("Fechamentos listados", len(registros))
    m2.metric("Caixa somado (recorte)", _brl(total_caixa))
    m3.metric("Fechados / Rascunhos", f"{qtd_fechados} / {qtd_rascunho}")

    linhas_tabela = []
    for r in registros:
        ini = _fmt_data_br(str(r.get("data_inicio", "")))
        fim = _fmt_data_br(str(r.get("data_fim", "")))
        linhas_tabela.append(
            {
                "Ref.": f"#{int(r['id'])}",
                "Local": str(r.get("local_nome", "")),
                "Período": ini if ini == fim else f"{ini} – {fim}",
                "Status": str(r.get("status", "")).upper(),
                "Cartão": _brl(float(r.get("entrada_cartao", 0.0) or 0.0)),
                "Dinheiro": _brl(float(r.get("entrada_dinheiro", 0.0) or 0.0)),
                "Pix": _brl(float(r.get("entrada_pix", 0.0) or 0.0)),
                "Caixa Total": _brl(_caixa_registro(r)),
            }
        )

    st.dataframe(
        pd.DataFrame(linhas_tabela),
        use_container_width=True,
        hide_index=True,
        column_config={
            "Ref.": st.column_config.TextColumn("Ref.", width="small"),
            "Status": st.column_config.TextColumn("Status", width="small"),
        },
    )

    mapa_rotulos = {_rotulo_fechamento(r): int(r["id"]) for r in registros}
    rotulos = list(mapa_rotulos.keys())

    c1, c2, c3 = st.columns([3.2, 1.1, 1.1])
    rotulo_escolhido = c1.selectbox("Selecionar fechamento", rotulos, key="hist_sel_rotulo")
    escolhido_id = mapa_rotulos[rotulo_escolhido]

    if c2.button("Abrir para Editar", type="primary", use_container_width=True, key="hist_btn_editar"):
        st.session_state["fechamento_id_ativo"] = escolhido_id
        st.session_state.pop("grid_key", None)
        st.session_state.pop("fech_local_sync", None)
        st.session_state.pop("hist_confirm_excluir", None)
        st.rerun()

    if c3.button("Excluir", use_container_width=True, key="hist_btn_excluir"):
        if st.session_state.get("hist_confirm_excluir") == escolhido_id:
            excluir_fechamento(escolhido_id)
            if st.session_state.get("fechamento_id_ativo") == escolhido_id:
                st.session_state.pop("fechamento_id_ativo", None)
                st.session_state.pop("grid_key", None)
                st.session_state.pop("fech_local_sync", None)
            st.session_state.pop("hist_confirm_excluir", None)
            st.rerun()
        else:
            st.session_state["hist_confirm_excluir"] = escolhido_id

    if st.session_state.get("hist_confirm_excluir") == escolhido_id:
        st.warning(f"Clique em **Excluir** novamente para confirmar a remoção de: `{rotulo_escolhido}`.")