from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.paths import DB_PATH

# Paleta pensada para alto contraste tanto no modo claro quanto no escuro
COR_AZUL = "#38BDF8"
COR_AZUL_FORTE = "#0284C7"
COR_VERDE = "#34D399"
COR_AMBAR = "#FBBF24"
COR_ROXO = "#A78BFA"
COR_VERMELHO = "#F87171"
COR_ARDOSIA = "#94A3B8"

ROTULOS_DEDUCAO: dict[str, str] = {
    "troco_ida": "Troco p/ feira",
    "recebimento_anterior": "Fiado anterior",
    "devolucao": "Devolução",
    "outros": "Outros",
}


def _brl(val: float) -> str:
    s = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def _pct_br(val: float, casas: int = 2) -> str:
    return f"{val:.{casas}f}".replace(".", ",") + "%"


def _fmt_data_br(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(str(iso_str)).strftime("%d/%m/%Y")
    except Exception:
        return str(iso_str)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@st.cache_data(ttl=10)
def _carregar_fechamentos_resumo() -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    with _conn() as conn:
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(fechamentos)").fetchall()
        }
        col_contado = (
            "f.entrada_dinheiro_contado"
            if "entrada_dinheiro_contado" in cols
            else "f.entrada_dinheiro AS entrada_dinheiro_contado"
        )
        tem_ded = bool(
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fechamento_deducoes_dinheiro'"
            ).fetchone()
        )
        tem_sai = bool(
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fechamento_saidas_dinheiro'"
            ).fetchone()
        )
        sub_ded = (
            "COALESCE((SELECT SUM(valor) FROM fechamento_deducoes_dinheiro d WHERE d.fechamento_id = f.id), 0) AS total_ded_din"
            if tem_ded
            else "0.0 AS total_ded_din"
        )
        sub_sai = (
            "COALESCE((SELECT SUM(valor) FROM fechamento_saidas_dinheiro s WHERE s.fechamento_id = f.id), 0) AS total_sai_din"
            if tem_sai
            else "0.0 AS total_sai_din"
        )

        rows = conn.execute(
            f"""
            SELECT
                f.id,
                l.nome AS local,
                f.data_inicio,
                f.data_fim,
                f.status,
                f.taxa_cartao_pct,
                f.entrada_cartao,
                f.entrada_dinheiro,
                {col_contado},
                f.entrada_pix,
                f.desp_embalagem,
                f.desp_almoco,
                f.desp_outros,
                f.comb_qtd,
                f.comb_valor_unit,
                f.gelo_qtd,
                f.gelo_valor_unit,
                {sub_ded},
                {sub_sai},
                COALESCE((SELECT SUM(quantidade * valor) FROM fechamento_mao_de_obra m WHERE m.fechamento_id = f.id), 0) AS total_mo,
                COALESCE((SELECT SUM(fi.ida_kg * fi.venda_unit) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS bruto_ida_est,
                COALESCE((SELECT SUM((fi.ida_kg - fi.volta_kg) * fi.venda_unit) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS bruto_real,
                COALESCE((SELECT SUM((fi.ida_kg - fi.volta_kg) * fi.custo_unit) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS custo_real,
                COALESCE((SELECT SUM(fi.ida_kg) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS ida_kg,
                COALESCE((SELECT SUM(fi.volta_kg) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS volta_kg,
                COALESCE((SELECT SUM(fi.ida_kg - fi.volta_kg) FROM fechamento_itens fi WHERE fi.fechamento_id = f.id), 0) AS vendido_kg
            FROM fechamentos f
            JOIN locais l ON l.id = f.local_id
            ORDER BY f.data_fim ASC, f.id ASC
            """
        ).fetchall()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame([dict(r) for r in rows])
    df["data_fim_dt"] = pd.to_datetime(df["data_fim"], errors="coerce").dt.date
    df["caixa_real"] = df["entrada_cartao"] + df["entrada_dinheiro"] + df["entrada_pix"]
    df["taxa_cartao_val"] = df["entrada_cartao"] * (df["taxa_cartao_pct"] / 100.0)
    df["total_comb"] = df["comb_qtd"] * df["comb_valor_unit"]
    df["total_gelo"] = df["gelo_qtd"] * df["gelo_valor_unit"]
    df["total_despesas"] = (
        df["total_mo"]
        + df["total_comb"]
        + df["total_gelo"]
        + df["taxa_cartao_val"]
        + df["desp_embalagem"]
        + df["desp_almoco"]
        + df["desp_outros"]
    )
    df["diferenca_caixa"] = df["caixa_real"] - df["bruto_real"]
    df["lucro_aparente"] = df["bruto_real"] - df["custo_real"] - df["total_despesas"]
    df["lucro_real"] = (df["caixa_real"] - df["custo_real"]) - df["total_despesas"]
    df["margem_liq_pct"] = df.apply(
        lambda r: (r["lucro_real"] / r["bruto_real"] * 100.0) if r["bruto_real"] > 0 else 0.0,
        axis=1,
    )
    df["desp_pct_bruto"] = df.apply(
        lambda r: (r["total_despesas"] / r["bruto_real"] * 100.0) if r["bruto_real"] > 0 else 0.0,
        axis=1,
    )
    return df


@st.cache_data(ttl=10)
def _carregar_itens_fechamentos(fechamento_ids: tuple[int, ...]) -> pd.DataFrame:
    if not fechamento_ids or not DB_PATH.exists():
        return pd.DataFrame()
    placeholders = ",".join("?" for _ in fechamento_ids)
    with _conn() as conn:
        rows = conn.execute(
            f"""
            SELECT
                fi.fechamento_id,
                f.data_fim,
                l.nome AS local,
                p.nome AS produto,
                fi.ida_kg,
                fi.volta_kg,
                (fi.ida_kg - fi.volta_kg) AS vendido_kg,
                fi.custo_unit,
                fi.venda_unit,
                (fi.ida_kg - fi.volta_kg) * fi.venda_unit AS bruto,
                (fi.ida_kg - fi.volta_kg) * fi.custo_unit AS custo_total,
                ((fi.ida_kg - fi.volta_kg) * fi.venda_unit) - ((fi.ida_kg - fi.volta_kg) * fi.custo_unit) AS lucro_item
            FROM fechamento_itens fi
            JOIN fechamentos f ON f.id = fi.fechamento_id
            JOIN locais l ON l.id = f.local_id
            JOIN produtos p ON p.id = fi.produto_id
            WHERE fi.fechamento_id IN ({placeholders})
              AND (fi.ida_kg > 0 OR fi.volta_kg > 0)
            """,
            fechamento_ids,
        ).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


@st.cache_data(ttl=10)
def _carregar_deducoes_fechamentos(fechamento_ids: tuple[int, ...]) -> pd.DataFrame:
    if not fechamento_ids or not DB_PATH.exists():
        return pd.DataFrame()
    placeholders = ",".join("?" for _ in fechamento_ids)
    with _conn() as conn:
        existe = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fechamento_deducoes_dinheiro'"
        ).fetchone()
        if not existe:
            return pd.DataFrame()
        rows = conn.execute(
            f"""
            SELECT tipo, valor
            FROM fechamento_deducoes_dinheiro
            WHERE fechamento_id IN ({placeholders})
            """,
            fechamento_ids,
        ).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


def _estilo_plotly(fig: go.Figure, altura: int = 350, slider_datas: bool = False) -> go.Figure:
    fig.update_layout(
        height=altura,
        margin=dict(l=16, r=16, t=46, b=18),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Segoe UI, Arial, sans-serif", size=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        hovermode="x unified" if slider_datas else "closest",
    )
    fig.update_xaxes(
        showgrid=True,
        gridcolor="rgba(148,163,184,0.22)",
        rangeslider=dict(visible=slider_datas, thickness=0.08, bgcolor="rgba(56,189,248,0.08)"),
    )
    fig.update_yaxes(showgrid=True, gridcolor="rgba(148,163,184,0.22)")
    return fig


def _card_destaque(
    titulo: str,
    valor: str,
    subtexto: str,
    cor_borda: str = COR_AZUL,
    cor_fundo: str = "rgba(56, 189, 248, 0.08)",
) -> str:
    return (
        f"<div style='border:1px solid rgba(148,163,184,0.35);border-left:5px solid {cor_borda};"
        f"background:{cor_fundo};border-radius:10px;padding:12px 14px;'>"
        f"<div style='font-size:0.74rem;text-transform:uppercase;letter-spacing:0.04em;opacity:0.82;font-weight:700;'>{titulo}</div>"
        f"<div style='font-size:1.38rem;font-weight:800;margin-top:2px;line-height:1.2;'>{valor}</div>"
        f"<div style='font-size:0.80rem;margin-top:4px;opacity:0.9;'>{subtexto}</div>"
        f"</div>"
    )


def render_tab_bi() -> None:
    df_f = _carregar_fechamentos_resumo()
    if df_f.empty:
        st.info("Ainda não há fechamentos salvos no banco para montar o dashboard.")
        return

    st.markdown("### Filtros e Janela de Tempo")
    c_f1, c_f2, c_f3, c_f4 = st.columns([1.4, 1.1, 1.4, 1.1])
    locais_disp = ["Todos os locais"] + sorted(df_f["local"].unique().tolist())
    local_sel = c_f1.selectbox("Ponto / Feira", locais_disp, key="bi_local")

    status_disp = ["Todos", "fechado", "rascunho"]
    status_sel = c_f2.selectbox("Status", status_disp, key="bi_status")

    escopo = c_f3.radio(
        "Escopo",
        ["Consolidado do recorte", "Fechamento específico"],
        horizontal=True,
        key="bi_escopo",
    )
    metrica_prod = c_f4.selectbox(
        "Ranking por",
        ["Faturamento (R$)", "Lucro (R$)", "Volume (kg)", "Margem (%)"],
        key="bi_metrica",
    )

    df_base = df_f.copy()
    if local_sel != "Todos os locais":
        df_base = df_base[df_base["local"] == local_sel]
    if status_sel != "Todos":
        df_base = df_base[df_base["status"] == status_sel]

    if df_base.empty:
        st.warning("Nenhum fechamento encontrado para esse filtro de local/status.")
        return

    datas_unicas = sorted(df_base["data_fim_dt"].dropna().unique().tolist())
    if len(datas_unicas) >= 2:
        c_at1, c_at2, c_at3, c_at4 = st.columns([1, 1, 1, 5])
        max_dt = datas_unicas[-1]
        if c_at1.button("Tudo", key="bi_btn_tudo", use_container_width=True):
            st.session_state["bi_range_datas"] = (datas_unicas[0], max_dt)
        if c_at2.button("30 dias", key="bi_btn_30d", use_container_width=True):
            corte = max_dt - timedelta(days=30)
            inicio_30 = next((d for d in datas_unicas if d >= corte), datas_unicas[0])
            st.session_state["bi_range_datas"] = (inicio_30, max_dt)
        if c_at3.button("90 dias", key="bi_btn_90d", use_container_width=True):
            corte = max_dt - timedelta(days=90)
            inicio_90 = next((d for d in datas_unicas if d >= corte), datas_unicas[0])
            st.session_state["bi_range_datas"] = (inicio_90, max_dt)

        valor_atual = st.session_state.get("bi_range_datas", (datas_unicas[0], max_dt))
        ini_clamp = valor_atual[0] if valor_atual[0] in datas_unicas else datas_unicas[0]
        fim_clamp = valor_atual[1] if valor_atual[1] in datas_unicas else max_dt
        if ini_clamp > fim_clamp:
            ini_clamp, fim_clamp = datas_unicas[0], max_dt

        range_datas = st.select_slider(
            "Barra de zoom de datas (arraste início e fim, ou use 'de tal data para frente')",
            options=datas_unicas,
            value=(ini_clamp, fim_clamp),
            format_func=lambda d: d.strftime("%d/%m/%Y"),
            key="bi_slider_datas",
        )
        st.session_state["bi_range_datas"] = range_datas
        df_periodo = df_base[
            (df_base["data_fim_dt"] >= range_datas[0]) & (df_base["data_fim_dt"] <= range_datas[1])
        ].copy()
    else:
        df_periodo = df_base.copy()

    if df_periodo.empty:
        st.info("Sem fechamentos na janela selecionada.")
        return

    if escopo == "Fechamento específico":
        opcoes_fech = {
            f"#{int(r['id'])} — {r['local']} ({_fmt_data_br(r['data_inicio'])} a {_fmt_data_br(r['data_fim'])})": int(r["id"])
            for _, r in df_periodo.sort_values(["data_fim", "id"], ascending=[False, False]).iterrows()
        }
        rotulo_sel = st.selectbox("Fechamento selecionado", list(opcoes_fech.keys()), key="bi_fid")
        ids_alvo = (opcoes_fech[rotulo_sel],)
    else:
        ids_alvo = tuple(int(x) for x in df_periodo["id"].tolist())

    df_rec = df_periodo[df_periodo["id"].isin(ids_alvo)].copy()
    df_itens = _carregar_itens_fechamentos(ids_alvo)
    df_ded = _carregar_deducoes_fechamentos(ids_alvo)

    total_bruto = float(df_itens["bruto"].sum()) if not df_itens.empty else float(df_rec["bruto_real"].sum())
    total_custo_itens = float(df_itens["custo_total"].sum()) if not df_itens.empty else float(df_rec["custo_real"].sum())
    caixa_real = float(df_rec["caixa_real"].sum())
    total_desp = float(df_rec["total_despesas"].sum())
    dif_caixa = caixa_real - total_bruto
    lucro_bruto_itens = total_bruto - total_custo_itens
    lucro_aparente = lucro_bruto_itens - total_desp
    lucro_real = (caixa_real - total_custo_itens) - total_desp

    margem_itens_pct = (lucro_bruto_itens / total_bruto * 100.0) if total_bruto > 0 else 0.0
    desp_pct = (total_desp / total_bruto * 100.0) if total_bruto > 0 else 0.0
    aparente_pct = (lucro_aparente / total_bruto * 100.0) if total_bruto > 0 else 0.0
    liquida_pct = (lucro_real / total_bruto * 100.0) if total_bruto > 0 else 0.0

    kg_ida = float(df_rec["ida_kg"].sum())
    kg_volta = float(df_rec["volta_kg"].sum())
    kg_vendido = float(df_itens["vendido_kg"].sum()) if not df_itens.empty else float(df_rec["vendido_kg"].sum())
    giro_pct = (kg_vendido / kg_ida * 100.0) if kg_ida > 0 else 0.0
    volta_pct = (kg_volta / kg_ida * 100.0) if kg_ida > 0 else 0.0

    st.markdown("#### Destaques do Recorte")
    d1, d2, d3, d4 = st.columns(4)
    d1.markdown(
        _card_destaque(
            "Faturamento Bruto",
            _brl(total_bruto),
            f"Margem itens (ponderada): <b>{_pct_br(margem_itens_pct)}</b>",
            cor_borda=COR_AZUL,
            cor_fundo="rgba(56, 189, 248, 0.09)",
        ),
        unsafe_allow_html=True,
    )
    d2.markdown(
        _card_destaque(
            "Caixa Real",
            _brl(caixa_real),
            f"Dif. caixa: <b>{_brl(dif_caixa)}</b>",
            cor_borda=COR_VERMELHO if dif_caixa < -50 else COR_AZUL_FORTE,
            cor_fundo="rgba(248, 113, 113, 0.09)" if dif_caixa < -50 else "rgba(2, 132, 199, 0.09)",
        ),
        unsafe_allow_html=True,
    )
    d3.markdown(
        _card_destaque(
            "Despesas Operacionais",
            _brl(total_desp),
            f"Peso sobre bruto: <b>{_pct_br(desp_pct)}</b>",
            cor_borda=COR_AMBAR,
            cor_fundo="rgba(251, 191, 36, 0.09)",
        ),
        unsafe_allow_html=True,
    )
    d4.markdown(
        _card_destaque(
            "Lucro Real",
            _brl(lucro_real),
            f"Margem líquida: <b>{_pct_br(liquida_pct)}</b> | Aparente: {_pct_br(aparente_pct)}",
            cor_borda=COR_VERDE if lucro_real >= 0 else COR_VERMELHO,
            cor_fundo="rgba(52, 211, 153, 0.10)" if lucro_real >= 0 else "rgba(248, 113, 113, 0.10)",
        ),
        unsafe_allow_html=True,
    )

    st.caption(
        f"Fechamentos no recorte: <b>{len(df_rec)}</b> | "
        f"Volume vendido: <b>{kg_vendido:.1f} kg</b> ({_pct_br(giro_pct, 1)} de giro) | "
        f"Volta/depósito: <b>{kg_volta:.1f} kg</b> ({_pct_br(volta_pct, 1)} da ida) | "
        f"Lucro aparente: <b>{_brl(lucro_aparente)}</b>",
        unsafe_allow_html=True,
    )

    # Linha 1: Evolução temporal com zoom (range slider) + Ponte de resultado
    col_t1, col_t2 = st.columns([1.45, 1])
    with col_t1:
        df_evo = df_base.sort_values(["data_fim", "id"])
        fig_evo = go.Figure()
        fig_evo.add_trace(
            go.Bar(
                name="Caixa Real",
                x=df_evo["data_fim_dt"],
                y=df_evo["caixa_real"],
                marker_color=COR_AZUL,
            )
        )
        fig_evo.add_trace(
            go.Bar(
                name="Despesas",
                x=df_evo["data_fim_dt"],
                y=df_evo["total_despesas"],
                marker_color=COR_AMBAR,
            )
        )
        fig_evo.add_trace(
            go.Scatter(
                name="Lucro Real",
                x=df_evo["data_fim_dt"],
                y=df_evo["lucro_real"],
                mode="lines+markers",
                line=dict(color=COR_VERDE, width=3),
                marker=dict(color=COR_VERDE, size=7),
            )
        )
        fig_evo.update_layout(barmode="group", title="Evolução por Data (Zoom na barra inferior)")
        st.plotly_chart(_estilo_plotly(fig_evo, 390, slider_datas=True), use_container_width=True)

    with col_t2:
        ponte = go.Figure(
            go.Waterfall(
                orientation="v",
                measure=["relative", "relative", "relative", "relative", "total"],
                x=["Bruto Itens", "Dif. Caixa", "Custo Itens", "Despesas", "Lucro Real"],
                y=[total_bruto, dif_caixa, -total_custo_itens, -total_desp, lucro_real],
                decreasing={"marker": {"color": COR_VERMELHO}},
                increasing={"marker": {"color": COR_VERDE}},
                totals={"marker": {"color": COR_AZUL}},
                connector={"line": {"color": COR_ARDOSIA}},
            )
        )
        ponte.update_layout(title="Ponte de Resultado (Bruto → Lucro Real)")
        st.plotly_chart(_estilo_plotly(ponte, 390), use_container_width=True)

    # Linha 2: Ranking de produtos + Composição de despesas
    col_g1, col_g2 = st.columns([1.35, 1])
    with col_g1:
        if not df_itens.empty:
            grp = df_itens.groupby("produto", as_index=False)[["bruto", "custo_total", "lucro_item", "vendido_kg"]].sum()
            grp["margem_pct"] = grp.apply(
                lambda r: (r["lucro_item"] / r["bruto"] * 100.0) if r["bruto"] > 0 else 0.0,
                axis=1,
            )
            col_ord = {
                "Faturamento (R$)": "bruto",
                "Lucro (R$)": "lucro_item",
                "Volume (kg)": "vendido_kg",
                "Margem (%)": "margem_pct",
            }[metrica_prod]
            top10 = grp.sort_values(col_ord, ascending=True).tail(10)
            fig_top = px.bar(
                top10,
                x=col_ord,
                y="produto",
                orientation="h",
                title=f"Top 10 Produtos — {metrica_prod}",
                color_discrete_sequence=[COR_AZUL],
            )
            st.plotly_chart(_estilo_plotly(fig_top, 360), use_container_width=True)
        else:
            st.info("Sem itens movimentados no recorte.")

    with col_g2:
        desp_parts = pd.DataFrame(
            {
                "Categoria": [
                    "Mão de Obra",
                    "Gelo",
                    "Taxa Cartão",
                    "Almoço/Café",
                    "Embalagem",
                    "Combustível",
                    "Outros",
                ],
                "Valor": [
                    float(df_rec["total_mo"].sum()),
                    float(df_rec["total_gelo"].sum()),
                    float(df_rec["taxa_cartao_val"].sum()),
                    float(df_rec["desp_almoco"].sum()),
                    float(df_rec["desp_embalagem"].sum()),
                    float(df_rec["total_comb"].sum()),
                    float(df_rec["desp_outros"].sum()),
                ],
            }
        )
        desp_parts = desp_parts[desp_parts["Valor"] > 0].sort_values("Valor", ascending=True)
        if not desp_parts.empty:
            desp_parts["% Desp."] = desp_parts["Valor"] / desp_parts["Valor"].sum() * 100.0
            fig_desp = px.bar(
                desp_parts,
                x="Valor",
                y="Categoria",
                orientation="h",
                hover_data={"% Desp.": ":.2f"},
                title="Onde Foi o Dinheiro (Despesas + %)",
                color_discrete_sequence=[COR_AMBAR],
            )
            st.plotly_chart(_estilo_plotly(fig_desp, 360), use_container_width=True)
        else:
            st.info("Sem despesas lançadas no recorte.")

    # Linha 3: Mix de entradas + Comparativo por ponto / Matriz de produtos
    col_g3, col_g4 = st.columns(2)
    with col_g3:
        entradas = pd.DataFrame(
            {
                "Meio": ["Cartão", "Dinheiro", "Pix"],
                "Valor": [
                    float(df_rec["entrada_cartao"].sum()),
                    float(df_rec["entrada_dinheiro"].sum()),
                    float(df_rec["entrada_pix"].sum()),
                ],
            }
        )
        entradas = entradas[entradas["Valor"] > 0]
        if not entradas.empty:
            fig_ent = px.pie(
                entradas,
                names="Meio",
                values="Valor",
                hole=0.55,
                title="Mix de Entradas no Caixa",
                color_discrete_sequence=[COR_AZUL, COR_VERDE, COR_ROXO],
            )
            st.plotly_chart(_estilo_plotly(fig_ent, 340), use_container_width=True)
        else:
            st.info("Sem entradas no caixa registradas.")

    with col_g4:
        if len(df_periodo["local"].unique()) > 1 and local_sel == "Todos os locais":
            por_local = (
                df_periodo.groupby("local", as_index=False)[["bruto_real", "caixa_real", "total_despesas", "lucro_real"]]
                .sum()
            )
            fig_loc = go.Figure(
                [
                    go.Bar(name="Caixa Real", x=por_local["local"], y=por_local["caixa_real"], marker_color=COR_AZUL),
                    go.Bar(name="Despesas", x=por_local["local"], y=por_local["total_despesas"], marker_color=COR_AMBAR),
                    go.Bar(name="Lucro Real", x=por_local["local"], y=por_local["lucro_real"], marker_color=COR_VERDE),
                ]
            )
            fig_loc.update_layout(barmode="group", title="Comparativo por Ponto (no período)")
            st.plotly_chart(_estilo_plotly(fig_loc, 340), use_container_width=True)
        elif not df_itens.empty:
            grp_sc = df_itens.groupby("produto", as_index=False)[["bruto", "lucro_item", "vendido_kg"]].sum()
            grp_sc["margem_pct"] = grp_sc.apply(
                lambda r: (r["lucro_item"] / r["bruto"] * 100.0) if r["bruto"] > 0 else 0.0,
                axis=1,
            )
            fig_sc = px.scatter(
                grp_sc,
                x="bruto",
                y="margem_pct",
                size="vendido_kg",
                hover_name="produto",
                title="Matriz Produto: Faturamento vs. Margem % (tamanho = kg)",
                labels={"bruto": "Faturamento (R$)", "margem_pct": "Margem (%)"},
                color_discrete_sequence=[COR_AZUL],
            )
            st.plotly_chart(_estilo_plotly(fig_sc, 340), use_container_width=True)
        else:
            st.info("Sem dados suficientes para comparativo.")

    # Auditoria rápida de dinheiro em espécie no recorte
    total_contado_rec = float(df_rec["entrada_dinheiro_contado"].sum())
    total_ded_rec = float(df_rec["total_ded_din"].sum())
    total_sai_rec = float(df_rec["total_sai_din"].sum())
    if total_contado_rec > 0 or total_ded_rec > 0 or total_sai_rec > 0:
        st.markdown("#### Reconciliação de Dinheiro em Papel (no recorte)")
        r1, r2, r3 = st.columns(3)
        r1.metric("Contado em papel", _brl(total_contado_rec))
        r2.metric("Abatimentos (troco/fiado/dev.)", _brl(total_ded_rec))
        r3.metric("Saídas em espécie na feira", _brl(total_sai_rec))
        if not df_ded.empty:
            grp_ded = df_ded.groupby("tipo", as_index=False)["valor"].sum()
            grp_ded["Categoria"] = grp_ded["tipo"].map(lambda t: ROTULOS_DEDUCAO.get(str(t), "Outros"))
            grp_ded = grp_ded[grp_ded["valor"] > 0]
            if not grp_ded.empty:
                st.caption(
                    "Abatimentos por tipo: "
                    + " | ".join(
                        f"**{row['Categoria']}:** {_brl(float(row['valor']))}"
                        for _, row in grp_ded.iterrows()
                    )
                )

    # Tabela detalhada + CSV
    if not df_itens.empty:
        st.markdown("#### Detalhamento por Produto (no recorte)")
        res_prod = (
            df_itens.groupby("produto", as_index=False)[["ida_kg", "volta_kg", "vendido_kg", "custo_total", "bruto", "lucro_item"]]
            .sum()
            .sort_values("bruto", ascending=False)
        )
        res_prod["margem_%"] = res_prod.apply(
            lambda r: _pct_br(r["lucro_item"] / r["bruto"] * 100.0) if r["bruto"] > 0 else "0,00%",
            axis=1,
        )
        res_prod["part_bruto_%"] = res_prod.apply(
            lambda r: _pct_br(r["bruto"] / total_bruto * 100.0) if total_bruto > 0 else "0,00%",
            axis=1,
        )
        st.dataframe(res_prod, hide_index=True, use_container_width=True)

        st.download_button(
            "Baixar detalhamento do recorte (CSV)",
            data=res_prod.to_csv(index=False, sep=";").encode("utf-8-sig"),
            file_name="bi_produtos_recorte.csv",
            mime="text/csv",
        )