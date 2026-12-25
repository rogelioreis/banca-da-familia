from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pandas as pd
import streamlit as st

from core.backup import criar_backup_db
from core.calculations import calcular_fechamento
from core.csv_importer import gerar_csv_modelo, parsear_csv_produtos
from core.parser import parse_soma_kg
from core.paths import EXPORTS_DIR
from db.repository import (
    TIPOS_DEDUCAO_DINHEIRO,
    add_produto_rapido,
    carregar_fechamento_completo,
    get_ultimo_preco_custo_local,
    list_locais,
    list_produtos,
    salvar_fechamento,
)
from ui.print_report import gerar_html_impressao_1_folha

PROMPT_IA_CSV = """Converta esta folha/imagem/PDF de balança em CSV puro usando ponto e vírgula (;).
Regras obrigatórias:
1. Cabeçalho exato: produto;ida;volta;custo;venda
2. Use vírgula como separador decimal nos números (ex.: 23,1; 14,50).
3. Se houver soma na folha (ex.: 1,8+40), mantenha a expressão exata.
4. Não invente linhas; se um produto estiver ilegível, escreva ERRO no campo correspondente.
5. Não inclua explicações antes ou depois do bloco CSV."""

ROTULOS_DEDUCAO: dict[str, str] = {
    "troco_ida": "Troco",
    "recebimento_anterior": "Fiado anterior",
    "devolucao": "Devolução",
    "outros": "Outros",
}
CODIGO_POR_ROTULO: dict[str, str] = {v: k for k, v in ROTULOS_DEDUCAO.items()}


def _fmt_data_br(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(iso_str).strftime("%d/%m/%Y")
    except Exception:
        return iso_str


def _brl(val: float) -> str:
    s = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def _pct_br(val: float, casas: int = 2) -> str:
    return f"{val:.{casas}f}".replace(".", ",") + "%"


def _montar_itens_iniciais(local_id: int, produtos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in produtos:
        custo, venda = get_ultimo_preco_custo_local(local_id, int(p["id"]))
        rows.append(
            {
                "produto_id": int(p["id"]),
                "produto_nome": p["nome"],
                "ida_str": "0",
                "volta_str": "0",
                "custo_unit": custo,
                "venda_unit": venda,
            }
        )
    return rows


def _normalizar_deducoes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        raw = str(r.get("tipo_rotulo") or r.get("tipo") or "outros").strip()
        if raw in CODIGO_POR_ROTULO:
            tipo = CODIGO_POR_ROTULO[raw]
        elif raw in TIPOS_DEDUCAO_DINHEIRO:
            tipo = raw
        else:
            tipo = "outros"
        out.append(
            {
                "tipo_rotulo": ROTULOS_DEDUCAO[tipo],
                "tipo": tipo,
                "descricao": str(r.get("descricao", "") or ""),
                "valor": float(r.get("valor", 0.0) or 0.0),
            }
        )
    return out


def _normalizar_saidas(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "descricao": str(r.get("descricao", "") or ""),
                "valor": float(r.get("valor", 0.0) or 0.0),
            }
        )
    return out


def _normalizar_acertos(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "descricao": str(r.get("descricao", "") or ""),
                "valor": float(r.get("valor", 0.0) or 0.0),
            }
        )
    return out


def render_tab_fechamento() -> None:
    locais = list_locais()
    produtos = list_produtos()
    local_map = {l["nome"]: l for l in locais}
    nomes_locais = list(local_map.keys())

    fid_ativo = st.session_state.get("fechamento_id_ativo")
    dados_carregados = carregar_fechamento_completo(int(fid_ativo)) if fid_ativo else None

    estado_sync = f"fid_{fid_ativo or 'novo'}"
    if st.session_state.get("fech_local_sync") != estado_sync:
        if dados_carregados:
            local_salvo = str(dados_carregados["cabecalho"].get("local_nome", ""))
            if local_salvo in local_map:
                st.session_state["fech_local_select"] = local_salvo
        elif "fech_local_select" not in st.session_state and nomes_locais:
            st.session_state["fech_local_select"] = nomes_locais[0]
        st.session_state["fech_local_sync"] = estado_sync

    # Bloco 0: Identificação do ponto e período
    with st.container(border=True):
        col_top1, col_top2, col_top3, col_top4 = st.columns([2, 1.2, 1.2, 1.2])
        local_nome = col_top1.selectbox("Local / Ponto", nomes_locais, key="fech_local_select")
        local_obj = local_map[local_nome]
        local_id = int(local_obj["id"])

        default_inicio = (
            date.fromisoformat(dados_carregados["cabecalho"]["data_inicio"])
            if dados_carregados
            else date.today()
        )
        default_fim = (
            date.fromisoformat(dados_carregados["cabecalho"]["data_fim"])
            if dados_carregados
            else date.today()
        )
        default_status = dados_carregados["cabecalho"]["status"] if dados_carregados else "rascunho"

        data_inicio = col_top2.date_input("Data Ida", value=default_inicio, format="DD/MM/YYYY")
        data_fim = col_top3.date_input("Data Fechamento", value=default_fim, format="DD/MM/YYYY")
        status = col_top4.selectbox(
            "Status",
            ["rascunho", "fechado"],
            index=0 if default_status == "rascunho" else 1,
        )

    # Bloco 1: Folha de Balança
    with st.container(border=True):
        c_t1, c_t2 = st.columns([5, 1.3])
        c_t1.markdown("### 1. Produtos (Folha de Balança)")
        with c_t2.popover("Dúvidas da folha"):
            st.markdown(
                "- **Ida / Volta:** aceita soma, ex.: `23,1+34`.\n"
                "- **CSV:** use `;` e vírgula decimal.\n"
                "- **Preços:** puxa o último registro do ponto."
            )

        c_act1, c_act2 = st.columns(2)
        with c_act1.expander("+ Adicionar produto", expanded=False):
            p1, p2, p3, p4 = st.columns([3, 1.2, 1.2, 1])
            novo_nome = p1.text_input("Nome")
            novo_custo = p2.number_input("Custo (R$)", min_value=0.0, step=0.5)
            novo_venda = p3.number_input("Venda (R$)", min_value=0.0, step=0.5)
            if p4.button("Salvar", use_container_width=True):
                try:
                    add_produto_rapido(novo_nome, novo_custo, novo_venda)
                    st.session_state.pop("grid_key", None)
                    st.success(f"Produto '{novo_nome}' salvo.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

        with c_act2.expander("Importar CSV", expanded=False):
            st.code(PROMPT_IA_CSV, language="text")
            c_dl, c_up = st.columns([1, 2])
            c_dl.download_button(
                "Baixar modelo",
                data=gerar_csv_modelo(produtos).encode("utf-8-sig"),
                file_name="modelo_fechamento_banca.csv",
                mime="text/csv",
                use_container_width=True,
            )
            arq_csv = c_up.file_uploader("Arquivo .csv", type=["csv", "txt"], key="upload_csv_produtos")
            texto_csv_colado = st.text_area(
                "Ou cole o CSV",
                height=100,
                placeholder="Anchova;20;16,9;22,00;38,00",
                key="texto_csv_produtos",
            )
            modo_csv = st.radio(
                "Modo",
                ["Atualizar encontrados", "Zerar grade e aplicar"],
                horizontal=True,
                key="modo_csv_produtos",
            )
            conteudo_csv = (
                arq_csv.getvalue().decode("utf-8-sig", errors="replace")
                if arq_csv is not None
                else texto_csv_colado
            )
            if conteudo_csv.strip():
                previa = parsear_csv_produtos(conteudo_csv, produtos)
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Origem": r.nome_origem,
                                "Produto": r.produto_nome,
                                "Status": r.status,
                                "Ida": r.ida_kg,
                                "Volta": r.volta_kg,
                                "Obs": r.mensagem,
                            }
                            for r in previa
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
                if st.button("Aplicar CSV", type="primary", key="btn_aplicar_csv"):
                    mapa_atual = {int(r["produto_id"]): dict(r) for r in st.session_state["grid_rows"]}
                    if modo_csv.startswith("Zerar"):
                        for item in mapa_atual.values():
                            item["ida_str"] = "0"
                            item["volta_str"] = "0"
                    aplicados = 0
                    for r in previa:
                        if r.produto_id is None or r.status == "erro":
                            continue
                        alvo = mapa_atual.get(r.produto_id)
                        if alvo is None:
                            continue
                        alvo["ida_str"] = str(r.ida_kg).replace(".", ",")
                        alvo["volta_str"] = str(r.volta_kg).replace(".", ",")
                        if r.custo_unit > 0:
                            alvo["custo_unit"] = r.custo_unit
                        if r.venda_unit > 0:
                            alvo["venda_unit"] = r.venda_unit
                        aplicados += 1
                    st.session_state["grid_rows"] = list(mapa_atual.values())
                    st.success(f"{aplicados} item(ns) aplicado(s).")
                    st.rerun()

        chave_grid = f"grid_{local_id}_{fid_ativo or 'novo'}"
        if st.session_state.get("grid_key") != chave_grid:
            if dados_carregados:
                mapa_salvos = {int(i["produto_id"]): i for i in dados_carregados["itens"]}
                base_rows = []
                for p in produtos:
                    pid = int(p["id"])
                    if pid in mapa_salvos:
                        s = mapa_salvos[pid]
                        base_rows.append(
                            {
                                "produto_id": pid,
                                "produto_nome": p["nome"],
                                "ida_str": str(s["ida_kg"]),
                                "volta_str": str(s["volta_kg"]),
                                "custo_unit": float(s["custo_unit"]),
                                "venda_unit": float(s["venda_unit"]),
                            }
                        )
                    else:
                        custo, venda = get_ultimo_preco_custo_local(local_id, pid)
                        base_rows.append(
                            {
                                "produto_id": pid,
                                "produto_nome": p["nome"],
                                "ida_str": "0",
                                "volta_str": "0",
                                "custo_unit": custo,
                                "venda_unit": venda,
                            }
                        )
            else:
                base_rows = _montar_itens_iniciais(local_id, produtos)
            st.session_state["grid_rows"] = base_rows
            st.session_state["grid_key"] = chave_grid

        col_f1, col_f2 = st.columns([3, 1])
        busca_prod = col_f1.text_input("Buscar produto", placeholder="Ex.: camarão, salmão, merlo...")
        ocultar_zerados = col_f2.checkbox("Só com movimento", value=False)

        grid_rows: list[dict[str, Any]] = st.session_state["grid_rows"]
        mapa_rows = {int(r["produto_id"]): r for r in grid_rows}

        ids_visiveis: list[int] = []
        for r in grid_rows:
            if busca_prod.strip() and busca_prod.strip().lower() not in str(r["produto_nome"]).lower():
                continue
            if ocultar_zerados:
                try:
                    ida_v = parse_soma_kg(r["ida_str"])
                    volta_v = parse_soma_kg(r["volta_str"])
                except ValueError:
                    ida_v, volta_v = 1.0, 0.0
                if ida_v == 0 and volta_v == 0:
                    continue
            ids_visiveis.append(int(r["produto_id"]))

        df_view = (
            pd.DataFrame([mapa_rows[pid] for pid in ids_visiveis])
            if ids_visiveis
            else pd.DataFrame(
                columns=["produto_id", "produto_nome", "ida_str", "volta_str", "custo_unit", "venda_unit"]
            )
        )

        editor_key = f"editor_{chave_grid}_{int(ocultar_zerados)}_{busca_prod.strip().lower()}"
        df_edit = st.data_editor(
            df_view[["produto_id", "produto_nome", "ida_str", "volta_str", "custo_unit", "venda_unit"]],
            hide_index=True,
            use_container_width=True,
            column_config={
                "produto_id": None,
                "produto_nome": st.column_config.TextColumn("Produto", disabled=True),
                "ida_str": st.column_config.TextColumn("Ida (kg)"),
                "volta_str": st.column_config.TextColumn("Volta (kg)"),
                "custo_unit": st.column_config.NumberColumn("Custo (R$)", min_value=0.0, step=0.5, format="%.2f"),
                "venda_unit": st.column_config.NumberColumn("Venda (R$)", min_value=0.0, step=0.5, format="%.2f"),
            },
            key=editor_key,
        )

        for _, row in df_edit.iterrows():
            pid = int(row["produto_id"])
            if pid in mapa_rows:
                mapa_rows[pid]["ida_str"] = str(row["ida_str"])
                mapa_rows[pid]["volta_str"] = str(row["volta_str"])
                mapa_rows[pid]["custo_unit"] = float(row["custo_unit"] or 0.0)
                mapa_rows[pid]["venda_unit"] = float(row["venda_unit"] or 0.0)
        st.session_state["grid_rows"] = list(mapa_rows.values())

    itens_parseados: list[dict[str, Any]] = []
    erros_parse: list[str] = []
    for r in st.session_state["grid_rows"]:
        try:
            ida_val = parse_soma_kg(r["ida_str"])
            volta_val = parse_soma_kg(r["volta_str"])
        except ValueError as e:
            erros_parse.append(str(e))
            ida_val, volta_val = 0.0, 0.0
        itens_parseados.append(
            {
                "produto_id": int(r["produto_id"]),
                "produto_nome": str(r["produto_nome"]),
                "ida_kg": ida_val,
                "volta_kg": volta_val,
                "custo_unit": float(r["custo_unit"] or 0.0),
                "venda_unit": float(r["venda_unit"] or 0.0),
            }
        )
    for err in erros_parse:
        st.error(err)

    cab_ant = dados_carregados["cabecalho"] if dados_carregados else {}

    # Blocos 2 e 3: Caixa e Despesas em containers separados
    col_esq, col_dir = st.columns(2)

    with col_esq:
        with st.container(border=True):
            eh1, eh2 = st.columns([4, 1.4])
            eh1.markdown("### 2. Entradas do Caixa")
            with eh2.popover("Como conferir"):
                st.markdown(
                    "- **Dinheiro contado:** total em papel na mão.\n"
                    "- **Abater:** o que não é venda do dia (troco, fiado anterior, devolução).\n"
                    "- **Somar:** gastos pagos com dinheiro do caixa (não duplica despesas)."
                )

            m1, m2, m3 = st.columns(3)
            entrada_cartao = m1.number_input(
                "Cartão (R$)", min_value=0.0, step=10.0, value=float(cab_ant.get("entrada_cartao", 0.0))
            )
            entrada_pix = m2.number_input(
                "Pix (R$)", min_value=0.0, step=10.0, value=float(cab_ant.get("entrada_pix", 0.0))
            )
            taxa_cartao_pct = m3.number_input(
                "Taxa Cartão (%)",
                min_value=0.0,
                max_value=20.0,
                step=0.1,
                value=float(cab_ant.get("taxa_cartao_pct", local_obj["taxa_cartao_padrao"])),
            )

            contado_default = float(
                cab_ant.get("entrada_dinheiro_contado", cab_ant.get("entrada_dinheiro", 0.0)) or 0.0
            )
            dinheiro_contado = st.number_input(
                "Dinheiro contado (R$)", min_value=0.0, step=10.0, value=contado_default
            )

            ded_base = (
                _normalizar_deducoes(dados_carregados["deducoes_dinheiro"])
                if dados_carregados and dados_carregados.get("deducoes_dinheiro")
                else [{"tipo_rotulo": ROTULOS_DEDUCAO["troco_ida"], "tipo": "troco_ida", "descricao": "", "valor": 0.0}]
            )
            st.caption("Abater do dinheiro contado")
            df_ded = st.data_editor(
                pd.DataFrame(ded_base)[["tipo_rotulo", "descricao", "valor"]],
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    "tipo_rotulo": st.column_config.SelectboxColumn(
                        "Tipo", options=list(ROTULOS_DEDUCAO.values()), required=True
                    ),
                    "descricao": st.column_config.TextColumn("Descrição (opcional)"),
                    "valor": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, step=10.0, format="%.2f"),
                },
                key=f"editor_ded_din_{fid_ativo or 'novo'}",
            )
            deducoes_dinheiro = _normalizar_deducoes(df_ded.to_dict(orient="records"))

            sai_base = (
                _normalizar_saidas(dados_carregados["saidas_dinheiro"])
                if dados_carregados and dados_carregados.get("saidas_dinheiro")
                else [{"descricao": "", "valor": 0.0}]
            )
            st.caption("Somar na entrada efetiva (saídas pagas em espécie)")
            df_sai = st.data_editor(
                pd.DataFrame(sai_base)[["descricao", "valor"]],
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    "descricao": st.column_config.TextColumn("Descrição (opcional)"),
                    "valor": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, step=10.0, format="%.2f"),
                },
                key=f"editor_sai_din_{fid_ativo or 'novo'}",
            )
            saidas_dinheiro = _normalizar_saidas(df_sai.to_dict(orient="records"))

            total_deducoes_din = round(sum(max(0.0, d["valor"]) for d in deducoes_dinheiro), 2)
            total_saidas_din = round(sum(max(0.0, s["valor"]) for s in saidas_dinheiro), 2)
            entrada_dinheiro = round(float(dinheiro_contado) - total_deducoes_din + total_saidas_din, 2)

            st.caption(
                f"Dinheiro efetivo: **{_brl(entrada_dinheiro)}** "
                f"({_brl(float(dinheiro_contado))} − {_brl(total_deducoes_din)} + {_brl(total_saidas_din)})"
            )

        with st.container(border=True):
            ah1, ah2 = st.columns([4, 1.4])
            ah1.markdown("### 3. Acertos / Fiado")
            with ah2.popover("O que entra aqui"):
                st.markdown(
                    "Vendas do dia ainda não recebidas na hora (ex.: **Eliseu**, **Anderson**). "
                    "Entra na conferência do caixa para bater com a balança."
                )

            acertos_base = (
                _normalizar_acertos(dados_carregados["acertos"])
                if dados_carregados and dados_carregados.get("acertos")
                else (
                    [{"descricao": "Acerto anterior", "valor": float(cab_ant["entrada_acertos"])}]
                    if float(cab_ant.get("entrada_acertos", 0.0) or 0.0) != 0.0
                    else [{"descricao": "", "valor": 0.0}]
                )
            )
            df_acertos = st.data_editor(
                pd.DataFrame(acertos_base)[["descricao", "valor"]],
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    "descricao": st.column_config.TextColumn("Cliente / Obs (opcional)"),
                    "valor": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, step=10.0, format="%.2f"),
                },
                key=f"editor_acertos_{fid_ativo or 'novo'}",
            )
            acertos_lista = _normalizar_acertos(df_acertos.to_dict(orient="records"))
            total_acertos = round(sum(max(0.0, a["valor"]) for a in acertos_lista), 2)
            st.caption(f"Total de acertos / fiado: **{_brl(total_acertos)}**")

    with col_dir:
        with st.container(border=True):
            st.markdown("### 4. Despesas Operacionais")
            g1, g2 = st.columns(2)
            comb_qtd = int(
                g1.number_input(
                    "Combustível (viagens)", min_value=0, step=1, format="%d", value=int(cab_ant.get("comb_qtd", 0))
                )
            )
            comb_val = g2.number_input(
                "Valor/viagem (R$)", min_value=0.0, step=5.0, value=float(cab_ant.get("comb_valor_unit", 100.0))
            )
            g3, g4 = st.columns(2)
            gelo_qtd = int(
                g3.number_input(
                    "Gelo (caixas)", min_value=0, step=1, format="%d", value=int(cab_ant.get("gelo_qtd", 0))
                )
            )
            gelo_val = g4.number_input(
                "Valor/caixa gelo (R$)", min_value=0.0, step=0.5, value=float(cab_ant.get("gelo_valor_unit", 9.0))
            )

            d1, d2, d3 = st.columns(3)
            desp_embalagem = d1.number_input(
                "Embalagem (R$)", min_value=0.0, step=5.0, value=float(cab_ant.get("desp_embalagem", 0.0))
            )
            desp_almoco = d2.number_input(
                "Almoço / Café (R$)", min_value=0.0, step=5.0, value=float(cab_ant.get("desp_almoco", 0.0))
            )
            desp_outros = d3.number_input(
                "Outros (R$)", min_value=0.0, step=5.0, value=float(cab_ant.get("desp_outros", 0.0))
            )

            st.caption("Mão de obra")
            mo_base = (
                dados_carregados["mao_de_obra"]
                if dados_carregados and dados_carregados["mao_de_obra"]
                else [{"nome_pessoa": "", "quantidade": 1, "valor": 150.0}]
            )
            df_mo = st.data_editor(
                pd.DataFrame(mo_base),
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    "nome_pessoa": st.column_config.TextColumn("Nome"),
                    "quantidade": st.column_config.NumberColumn("Qtd", min_value=1, step=1, format="%d"),
                    "valor": st.column_config.NumberColumn("Valor unit. (R$)", min_value=0.0, step=10.0, format="%.2f"),
                },
                key="editor_mo",
            )
            mao_de_obra = df_mo.to_dict(orient="records")

        with st.container(border=True):
            st.markdown("### 5. Repartição e Observações")
            incluir_rep_pdf = st.checkbox("Incluir repartição na impressão de 1 folha", value=True)
            rep_base = (
                dados_carregados["reparticoes"]
                if dados_carregados and dados_carregados["reparticoes"]
                else [{"destino": "Sócio 1", "percentual": 50.0}, {"destino": "Sócio 2", "percentual": 50.0}]
            )
            df_rep = st.data_editor(
                pd.DataFrame(rep_base),
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    "destino": st.column_config.TextColumn("Destino / Sócio"),
                    "percentual": st.column_config.NumberColumn(
                        "%", min_value=0.0, max_value=100.0, step=5.0, format="%.1f"
                    ),
                },
                key="editor_rep",
            )
            reparticoes = df_rep.to_dict(orient="records")
            observacoes = st.text_area("Observações", value=str(cab_ant.get("observacoes", "")), height=70)

    cabecalho = {
        "local_id": local_id,
        "local_nome": local_nome,
        "data_inicio": data_inicio.isoformat(),
        "data_fim": data_fim.isoformat(),
        "status": status,
        "taxa_cartao_pct": float(taxa_cartao_pct),
        "entrada_cartao": float(entrada_cartao),
        "entrada_dinheiro": float(entrada_dinheiro),
        "entrada_dinheiro_contado": float(dinheiro_contado),
        "entrada_pix": float(entrada_pix),
        "entrada_acertos": float(total_acertos),
        "desp_embalagem": float(desp_embalagem),
        "desp_almoco": float(desp_almoco),
        "desp_outros": float(desp_outros),
        "comb_qtd": comb_qtd,
        "comb_valor_unit": float(comb_val),
        "gelo_qtd": gelo_qtd,
        "gelo_valor_unit": float(gelo_val),
        "mao_de_obra": mao_de_obra,
        "deducoes_dinheiro": deducoes_dinheiro,
        "saidas_dinheiro": saidas_dinheiro,
        "acertos": acertos_lista,
        "observacoes": observacoes,
    }

    itens_calc, resumo = calcular_fechamento(cabecalho, itens_parseados, mao_de_obra, reparticoes)

    for alerta in resumo.alertas_itens:
        st.warning(alerta)
    if abs(resumo.soma_reparticao_pct - 100.0) > 0.01 and reparticoes:
        st.warning(f"A soma da repartição está em {resumo.soma_reparticao_pct:.1f}% (ideal: 100%).")

    base_pct = resumo.total_bruto if resumo.total_bruto > 0 else 0.0
    desp_pct = (resumo.total_despesas / base_pct * 100.0) if base_pct > 0 else 0.0
    aparente_pct = (resumo.lucro_aparente / base_pct * 100.0) if base_pct > 0 else 0.0
    margem_liquida_pct = (resumo.lucro_real / base_pct * 100.0) if base_pct > 0 else 0.0

    with st.container(border=True):
        st.markdown("### 6. Resumo do Fechamento")
        k1, k2, k3, k4, k5, k6 = st.columns(6)
        k1.metric("Total Bruto", _brl(resumo.total_bruto))
        k2.metric("Caixa Real", _brl(resumo.caixa_real))
        k3.metric("Diferença Caixa", _brl(resumo.diferenca_caixa))
        k4.metric("Despesas", _brl(resumo.total_despesas), delta=f"{_pct_br(desp_pct, 2)} do bruto", delta_color="inverse")
        k5.metric("Lucro Aparente", _brl(resumo.lucro_aparente), delta=f"{_pct_br(aparente_pct, 2)} do bruto", delta_color="off")
        k6.metric("Lucro Real", _brl(resumo.lucro_real), delta=f"{_pct_br(margem_liquida_pct, 2)} margem", delta_color="normal")

        st.caption(
            f"Período: {_fmt_data_br(data_inicio.isoformat())} a {_fmt_data_br(data_fim.isoformat())} | "
            f"Acertos/Fiado: {_brl(total_acertos)} | "
            f"Retorno (volta): {resumo.total_volta_kg:.2f} kg ({_brl(resumo.estoque_volta_estimado)})"
        )

    b1, b2, b3 = st.columns(3)
    if b1.button("Salvar Fechamento + Backup", type="primary", use_container_width=True):
        novo_id = salvar_fechamento(
            int(fid_ativo) if fid_ativo else None,
            cabecalho,
            itens_parseados,
            mao_de_obra,
            reparticoes,
            deducoes_dinheiro=deducoes_dinheiro,
            saidas_dinheiro=saidas_dinheiro,
            acertos=acertos_lista,
        )
        criar_backup_db()
        st.session_state["fechamento_id_ativo"] = novo_id
        st.session_state.pop("fech_local_sync", None)
        st.success(f"Fechamento #{novo_id} salvo e backup criado.")

    if b2.button("Novo Fechamento (Limpar)", use_container_width=True):
        st.session_state.pop("fechamento_id_ativo", None)
        st.session_state.pop("grid_key", None)
        st.session_state.pop("fech_local_sync", None)
        st.rerun()

    html_rel = gerar_html_impressao_1_folha(
        cabecalho, itens_calc, resumo, incluir_reparticao=incluir_rep_pdf
    )
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    arq_html = (
        EXPORTS_DIR
        / f"fechamento_{local_nome.lower().replace(' ', '_')}_{data_fim.isoformat()}.html"
    )
    arq_html.write_text(html_rel, encoding="utf-8")
    b3.download_button(
        "Exportar 1 Folha (HTML/PDF)",
        data=html_rel.encode("utf-8"),
        file_name=arq_html.name,
        mime="text/html",
        use_container_width=True,
    )