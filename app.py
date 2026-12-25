from __future__ import annotations

import base64
from pathlib import Path

import streamlit as st

from core.paths import RESOURCE_DIR
from db.repository import init_db
from ui.tab_bi import render_tab_bi
from ui.tab_fechamento import render_tab_fechamento
from ui.tab_historico import render_tab_historico


def _resolver_logo() -> Path | None:
    candidatos = [
        RESOURCE_DIR / "assets" / "logo_banca.png",
        Path(__file__).resolve().parent / "assets" / "logo_banca.png",
    ]
    for p in candidatos:
        if p.exists():
            return p
    return None


def _logo_data_uri() -> str | None:
    logo = _resolver_logo()
    if not logo:
        return None
    b64 = base64.b64encode(logo.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


logo_path = _resolver_logo()
page_icon = str(logo_path) if logo_path else "🐟"

st.set_page_config(
    page_title="Banca da Família — Fechamento",
    page_icon=page_icon,
    layout="wide",
)
init_db()

logo_uri = _logo_data_uri()
if logo_uri:
    st.markdown(
        f"""
        <div style="display:flex;align-items:center;gap:12px;margin-bottom:8px;">
            <img src="{logo_uri}" alt="Banca da Família" style="height:52px;width:auto;border-radius:8px;object-fit:contain;" />
            <div>
                <h1 style="margin:0;font-size:1.75rem;line-height:1.15;">Banca da Família — Fechamento</h1>
                <div style="font-size:0.85rem;opacity:0.75;">Controle local de caixa, estoque, BI e impressão em 1 folha</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
else:
    st.title("Banca da Família — Fechamento")

abas = st.tabs(["Fechamento", "Histórico", "Dashboards (Plotly)"])

with abas[0]:
    render_tab_fechamento()
with abas[1]:
    render_tab_historico()
with abas[2]:
    render_tab_bi()