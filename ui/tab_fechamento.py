from __future__ import annotations

import difflib
import math
import re
import unicodedata
from datetime import date, datetime
from typing import Any

import pandas as pd
import streamlit as st

from core.backup import criar_backup_db
from core.calculations import calcular_fechamento
from core.csv_importer import gerar_csv_modelo, parsear_csv_produtos
from core.parser import normalizar_expressao_kg, parse_soma_kg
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

PROMPT_IA_CSV = """Analise esta folha, imagem ou PDF de balança com calma, linha por linha, da esquerda para a direita, conferindo colunas, rasuras e anotações manuscritas antes de responder.

Converta para CSV puro usando ponto e vírgula (;), seguindo estas regras:

1. Cabeçalho exato: produto;ida;volta;custo;venda
2. Envie APENAS os produtos que tiveram movimentação na operação (ida, expressão/ajuste, volta ou dúvida/rasura marcada como ERRO). Omita completamente os demais itens do catálogo que ficaram sem uso.
3. NÃO descarte uma linha só porque a coluna volta está em branco: se houve ida ou movimentação e não há retorno anotado na folha, mantenha a coluna volta vazia (;;) para conferência na prévia (não invente 0 no lugar de vazio).
4. Nome do produto:
   - Mantenha o nome limpo e preserve referência de corte/embalagem quando existir na folha (ex.: postas, filé, bandeja).
   - Mova valores, somas ou ajustes que estiverem escritos junto ao nome para a coluna ida ou volta correspondente.
5. Expressões em ida e volta:
   - Converta parênteses com sinal em expressão simples: (-4) -> -4, (+20) -> +20.
   - Use apenas números, +, - e ponto decimal (ex.: 20+20-4+12 ou 3.5+1.2-0.5).
   - Se houver expressão manuscrita na volta, mantenha a expressão na coluna volta em vez de somar de cabeça.
6. Números e falhas de leitura (ERRO parcial):
   - Use ponto (.) como separador decimal (ex.: 23.1; 14.50).
   - Deixe custo ou venda vazios (;;) quando não constarem na folha.
   - Marque ERRO exatamente no campo ou parcela ilegível/ambígua, preservando o restante da leitura. Exemplos: 10+20+5+ERRO, 12+ERRO-2, ERRO;10+4;0;;. Não invente valores e não apague o que deu para ler.
   - Se houver rasura, use a leitura mais nítida e não duplique a linha.
7. Saída:
   - Retorne APENAS o CSV puro, sem crases, sem títulos e sem comentários."""

MARCADORES_VAZIO = {"", "-", "—", "(vazio)", "vazio", "sem dado", "sem valor", "none", "nan", "null"}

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


def _fmt_kg_ponto(val: float) -> str:
    """Formata kg com ponto decimal e 0, 1 ou no máximo 2 casas (sem zeros à direita)."""
    v = round(float(val or 0.0), 2)
    if abs(v) < 1e-9:
        v = 0.0
    txt = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if txt in {"", "-0"} else txt


def _to_float_seguro(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).strip()
    if not s or s.lower() in MARCADORES_VAZIO:
        return default
    s = s.replace("R$", "").replace("r$", "").strip()
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        f = float(s)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _to_int_seguro(val: Any, default: int = 1, minimo: int = 0) -> int:
    f = _to_float_seguro(val, float(default))
    n = int(round(f))
    return max(minimo, n)


def _limpar_texto_celula(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s.lower() in {"none", "nan", "null"} else s


def _normalizar_texto(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto.lower())
    sem_acento = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    limpo = re.sub(r"[^a-z0-9\s]+", " ", sem_acento)
    tokens = sorted(t for t in limpo.split() if t)
    return " ".join(tokens)


def _buscar_similares(nome: str, produtos: list[dict[str, Any]], limite: int = 5) -> list[tuple[str, float]]:
    alvo = _normalizar_texto(nome)
    if not alvo:
        return []
    nomes = [str(p["nome"]) for p in produtos]
    mapa_norm = {_normalizar_texto(n): n for n in nomes}
    scores: dict[str, float] = {}

    for p_nome in nomes:
        p_norm = _normalizar_texto(p_nome)
        ratio_raw = difflib.SequenceMatcher(None, nome.lower().strip(), p_nome.lower().strip()).ratio()
        ratio_norm = difflib.SequenceMatcher(None, alvo, p_norm).ratio()
        score = max(ratio_raw, ratio_norm)
        tokens_alvo = set(alvo.split())
        tokens_prod = set(p_norm.split())
        if tokens_alvo and tokens_prod:
            inter = len(tokens_alvo & tokens_prod)
            union = len(tokens_alvo | tokens_prod)
            score = max(score, inter / union)
        if score >= 0.42:
            scores[p_nome] = score

    if alvo in mapa_norm:
        scores[mapa_norm[alvo]] = 1.0

    ordenados = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return ordenados[:limite]


def _avaliar_expressao_kg(
    expr_raw: str,
    fallback_kg: float,
    rotulo: str = "Ida",
    permitir_vazio_alerta: bool = False,
    total_ida_ref: float | None = None,
) -> tuple[str, float | None, str | None, bool]:
    """Retorna (expr_exibicao, total_ou_none, alerta_ou_none, veio_vazio)."""
    expr = _limpar_texto_celula(expr_raw)
    if expr.lower() in MARCADORES_VAZIO:
        alerta_vazio: str | None = None
        if permitir_vazio_alerta and (total_ida_ref is not None and total_ida_ref > 0):
            alerta_vazio = (
                f"{rotulo} sem valor/expressão: digite 0 se zerou ou informe o kg real na Expressão Volta."
            )
        return ("SEM DADO" if permitir_vazio_alerta else ""), 0.0, alerta_vazio, True

    expr_limpa = normalizar_expressao_kg(expr).replace(",", ".")
    if "ERRO" in expr_limpa.upper():
        return expr_limpa, None, f"{rotulo}: contém ERRO parcial; corrija na expressão.", False

    try:
        valor = round(float(parse_soma_kg(expr_limpa)), 2)
    except Exception:
        return expr_limpa, None, f"{rotulo}: expressão inválida '{expr_limpa}'.", False

    alerta: str | None = None
    if "-" in expr_limpa:
        alerta = f"{rotulo}: contém subtração (-); confira."
    elif valor < 0:
        alerta = f"{rotulo}: total negativo; confira."

    parcelas = re.findall(r"[+-]?\d+(?:\.\d+)?", expr_limpa)
    if any(re.fullmatch(r"[+-]?\d\.\d", t) for t in parcelas) and alerta is None:
        alerta = f"{rotulo}: decimal curto (ex.: 3.5); confira se não era dezena."

    return expr_limpa, valor, alerta, False


def _montar_csv_da_previa(preview_rows: list[dict[str, Any]]) -> str:
    linhas = ["produto;ida;volta;custo;venda"]
    for r in preview_rows:
        mapeado = _limpar_texto_celula(r.get("mapeado_para"))
        origem = _limpar_texto_celula(r.get("origem"))
        nome_csv = mapeado if (mapeado and mapeado != "(Não mapear / Criar novo)") else (origem or "ERRO")
        expr_ida = _limpar_texto_celula(r.get("expr_ida")) or _fmt_kg_ponto(
            _to_float_seguro(r.get("total_ida_num"))
        )
        expr_volta_raw = _limpar_texto_celula(r.get("expr_volta"))
        expr_volta = "" if expr_volta_raw.lower() in MARCADORES_VAZIO else expr_volta_raw
        custo_csv = f"{_to_float_seguro(r.get('custo_unit')):.2f}"
        venda_csv = f"{_to_float_seguro(r.get('venda_unit')):.2f}"
        linhas.append(f"{nome_csv};{expr_ida};{expr_volta};{custo_csv};{venda_csv}")
    return "\n".join(linhas)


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
                "custo_unit": _to_float_seguro(custo, 0.0),
                "venda_unit": _to_float_seguro(venda, 0.0),
            }
        )
    return rows


def _normalizar_deducoes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        raw = _limpar_texto_celula(r.get("tipo_rotulo") or r.get("tipo") or "outros")
        desc = _limpar_texto_celula(r.get("descricao"))
        val = max(0.0, _to_float_seguro(r.get("valor"), 0.0))
        if not raw and not desc and val == 0.0:
            continue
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
                "descricao": desc,
                "valor": val,
            }
        )
    return out


def _normalizar_saidas(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        desc = _limpar_texto_celula(r.get("descricao"))
        val = max(0.0, _to_float_seguro(r.get("valor"), 0.0))
        if not desc and val == 0.0:
            continue
        out.append({"descricao": desc, "valor": val})
    return out


def _normalizar_acertos(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        desc = _limpar_texto_celula(r.get("descricao"))
        val = max(0.0, _to_float_seguro(r.get("valor"), 0.0))
        if not desc and val == 0.0:
            continue
        out.append({"descricao": desc, "valor": val})
    return out


def _normalizar_mao_de_obra(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        nome = _limpar_texto_celula(r.get("nome_pessoa"))
        raw_qtd = r.get("quantidade")
        raw_val = r.get("valor")
        qtd_is_empty = (
            raw_qtd is None
            or (isinstance(raw_qtd, float) and math.isnan(raw_qtd))
            or _limpar_texto_celula(raw_qtd) == ""
        )
        val_is_empty = (
            raw_val is None
            or (isinstance(raw_val, float) and math.isnan(raw_val))
            or _limpar_texto_celula(raw_val) == ""
        )
        qtd = _to_int_seguro(raw_qtd, default=1, minimo=1)
        val = max(0.0, _to_float_seguro(raw_val, 0.0))

        if not nome and qtd_is_empty and val_is_empty:
            continue
        if not nome and val == 0.0:
            continue
        out.append({"nome_pessoa": nome or "Ajudante", "quantidade": qtd, "valor": val})
    return out


def _normalizar_reparticoes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        destino = _limpar_texto_celula(r.get("destino"))
        raw_pct = r.get("percentual")
        pct_is_empty = (
            raw_pct is None
            or (isinstance(raw_pct, float) and math.isnan(raw_pct))
            or _limpar_texto_celula(raw_pct) == ""
        )
        pct = _to_float_seguro(raw_pct, 0.0)
        if not destino and pct_is_empty:
            continue
        out.append({"destino": destino or "Sócio", "percentual": max(0.0, pct)})
    return out


def _extrair_colunas_brutas_csv(conteudo_csv: str) -> list[dict[str, str]]:
    """Preserva expressões brutas e campos vazios (ex.: 10+20+5+ERRO e volta vazia ;;)."""
    linhas = [l.strip() for l in conteudo_csv.splitlines() if l.strip()]
    if not linhas:
        return []
    start = 1 if linhas[0].lower().startswith("produto;") else 0
    brutas: list[dict[str, str]] = []
    for linha in linhas[start:]:
        partes = [p.strip() for p in linha.split(";")]
        while len(partes) < 5:
            partes.append("")
        brutas.append(
            {
                "produto": partes[0],
                "ida": partes[1],
                "volta": partes[2],
                "custo": partes[3],
                "venda": partes[4],
            }
        )
    return brutas


def _construir_previa_rows(
    conteudo_csv: str,
    produtos: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    parsed = parsear_csv_produtos(conteudo_csv, produtos)
    brutas = _extrair_colunas_brutas_csv(conteudo_csv)
    nomes_produtos = [str(p["nome"]) for p in produtos]
    mapa_nome_id = {str(p["nome"]).lower(): int(p["id"]) for p in produtos}

    rows: list[dict[str, Any]] = []
    for idx, r in enumerate(parsed):
        bruta = brutas[idx] if idx < len(brutas) else {}
        origem = _limpar_texto_celula(bruta.get("produto") or r.nome_origem)
        sugestoes = _buscar_similares(r.produto_nome or origem, produtos, limite=1)
        melhor_nome, melhor_score = sugestoes[0] if sugestoes else ("", 0.0)

        status_raw = str(r.status or "").lower()
        if r.produto_id is not None and str(r.produto_nome) in nomes_produtos:
            mapeado = str(r.produto_nome)
            status_base = "similar" if status_raw == "sugestao" else status_raw
        elif melhor_nome and melhor_score >= 0.65:
            mapeado = melhor_nome
            status_base = "similar"
        else:
            mapeado = "(Não mapear / Criar novo)"
            status_base = "erro" if (origem.upper() == "ERRO" or status_raw == "erro") else "não encontrado"

        expr_ida_raw = _limpar_texto_celula(bruta.get("ida") or getattr(r, "expr_ida", ""))
        volta_crua = str(bruta.get("volta", "")).strip()
        volta_estava_vazia = volta_crua.lower() in MARCADORES_VAZIO
        expr_volta_raw = "SEM DADO" if volta_estava_vazia else volta_crua

        expr_ida_limpa, total_ida, alerta_ida, _ = _avaliar_expressao_kg(
            expr_ida_raw, _to_float_seguro(r.ida_kg), "Ida", permitir_vazio_alerta=False
        )
        total_ida_num = total_ida if total_ida is not None else round(_to_float_seguro(r.ida_kg), 2)

        expr_volta_limpa, total_volta, alerta_volta, volta_vazia = _avaliar_expressao_kg(
            expr_volta_raw,
            0.0,
            "Volta",
            permitir_vazio_alerta=True,
            total_ida_ref=total_ida_num,
        )
        volta_vazia = volta_vazia or volta_estava_vazia
        total_volta_num = total_volta if total_volta is not None else 0.0

        alertas_kg = [a for a in (alerta_ida, alerta_volta) if a]
        obs_partes = [_limpar_texto_celula(r.mensagem)]
        if status_base == "similar" and melhor_nome:
            obs_partes.append(f"Sugestão: {melhor_nome} ({int(melhor_score * 100)}%)")
        obs_partes.extend(alertas_kg)
        obs = " | ".join(dict.fromkeys(p for p in obs_partes if p))

        if (
            origem.upper() == "ERRO"
            or "ERRO" in expr_ida_limpa.upper()
            or "ERRO" in expr_volta_limpa.upper()
            or total_ida is None
            or total_volta is None
        ):
            status_base = "erro"

        rows.append(
            {
                "_row_id": idx,
                "status": status_base,
                "origem": origem,
                "mapeado_para": mapeado,
                "produto_id": mapa_nome_id.get(mapeado.lower()),
                "expr_ida": expr_ida_limpa,
                "total_ida_num": total_ida_num,
                "total_ida": _fmt_kg_ponto(total_ida_num),
                "expr_volta": "SEM DADO" if volta_vazia else expr_volta_limpa,
                "total_volta_num": total_volta_num,
                "total_volta": "SEM DADO" if volta_vazia else _fmt_kg_ponto(total_volta_num),
                "volta_vazia": volta_vazia,
                "volta_vazia_ant": volta_vazia,
                "custo_unit": round(_to_float_seguro(r.custo_unit), 2),
                "venda_unit": round(_to_float_seguro(r.venda_unit), 2),
                "obs": obs,
                "alerta_expr": " | ".join(alertas_kg),
            }
        )
    return rows


def render_tab_fechamento() -> None:
    locais = list_locais()
    produtos = list_produtos()
    if not locais:
        st.error("Nenhum local/ponto cadastrado no banco. Verifique o cadastro de locais antes de fechar.")
        return

    local_map = {l["nome"]: l for l in locais}
    nomes_locais = list(local_map.keys())
    nomes_produtos = [str(p["nome"]) for p in produtos]
    mapa_nome_id = {str(p["nome"]).lower(): int(p["id"]) for p in produtos}

    fid_ativo = st.session_state.get("fechamento_id_ativo")
    dados_carregados: dict[str, Any] | None = None
    if fid_ativo:
        try:
            dados_carregados = carregar_fechamento_completo(int(fid_ativo))
        except Exception as exc:
            st.warning(f"Não foi possível carregar o fechamento #{fid_ativo} ({exc}). Iniciando em branco.")
            st.session_state.pop("fechamento_id_ativo", None)
            fid_ativo = None

    estado_sync = f"fid_{fid_ativo or 'novo'}"
    if st.session_state.get("fech_local_sync") != estado_sync:
        if dados_carregados:
            local_salvo = str(dados_carregados["cabecalho"].get("local_nome", ""))
            if local_salvo in local_map:
                st.session_state["fech_local_select"] = local_salvo
        elif "fech_local_select" not in st.session_state and nomes_locais:
            st.session_state["fech_local_select"] = nomes_locais[0]
        st.session_state["fech_local_sync"] = estado_sync

    if "csv_pendente_substituir" in st.session_state:
        novo_csv = st.session_state.pop("csv_pendente_substituir")
        st.session_state["texto_csv_produtos"] = novo_csv
        st.session_state["csv_preview_sig"] = f"{len(novo_csv)}:{hash(novo_csv.strip())}"

    cab_ant = dados_carregados["cabecalho"] if dados_carregados else {}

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

    if data_fim < data_inicio:
        st.warning("A Data de Fechamento está anterior à Data de Ida. Confira o período.")

    # Bloco 1: Folha de Balança
    with st.container(border=True):
        c_t1, c_t2 = st.columns([5, 1.3])
        c_t1.markdown("### 1. Produtos (Folha de Balança)")
        with c_t2.popover("Dúvidas da folha"):
            st.markdown(
                "- **Fluxo ideal:** cole o CSV → confira nomes e expressões de Ida/Volta → aplique na grade.\n"
                "- **Volta `SEM DADO`:** digite `0` se acabou tudo ou informe o kg real na Expressão Volta.\n"
                "- **ERRO parcial:** ex. `10+20+5+ERRO` → corrija para `10+20+5+13` e a soma sai.\n"
                "- **Grade principal:** recebe sempre o **total calculado** (sem expressão)."
            )

        with st.expander("Importar CSV (colar folha convertida pela IA)", expanded=True):
            st.caption("Prompt para copiar e enviar junto da foto/PDF da folha de balança:")
            st.code(PROMPT_IA_CSV, language="text")

            c_dl, c_up = st.columns([1.2, 2.8])
            c_dl.download_button(
                "Baixar modelo .csv",
                data=gerar_csv_modelo(produtos).encode("utf-8-sig"),
                file_name="modelo_fechamento_banca.csv",
                mime="text/csv",
                use_container_width=True,
            )
            arq_csv = c_up.file_uploader(
                "Arquivo .csv / .txt",
                type=["csv", "txt"],
                key="upload_csv_produtos",
            )

            texto_csv_colado = st.text_area(
                "Cole o CSV aqui",
                height=140,
                placeholder="produto;ida;volta;custo;venda\nAnchova;20;;22.00;38.00",
                key="texto_csv_produtos",
            )

            c_modo, c_sync = st.columns([2.2, 1.3])
            modo_csv = c_modo.radio(
                "Modo ao aplicar na grade",
                ["Atualizar encontrados", "Zerar grade e aplicar"],
                horizontal=True,
                key="modo_csv_produtos",
            )

            conteudo_csv = ""
            if arq_csv is not None:
                try:
                    conteudo_csv = arq_csv.getvalue().decode("utf-8-sig", errors="replace")
                except Exception as exc:
                    st.error(f"Não foi possível ler o arquivo CSV enviado: {exc}")
            else:
                conteudo_csv = texto_csv_colado

            assinatura_csv = f"{len(conteudo_csv)}:{hash(conteudo_csv.strip())}" if conteudo_csv.strip() else ""

            preview_rows_atuais: list[dict[str, Any]] = st.session_state.get("csv_preview_rows") or []
            if c_sync.button(
                "Atualizar CSV com a prévia",
                use_container_width=True,
                disabled=not preview_rows_atuais,
                help="Substitui o texto do CSV acima pelos ajustes feitos na tabela de conferência.",
            ):
                st.session_state["csv_pendente_substituir"] = _montar_csv_da_previa(preview_rows_atuais)
                st.rerun()

            if assinatura_csv and st.session_state.get("csv_preview_sig") != assinatura_csv:
                try:
                    st.session_state["csv_preview_sig"] = assinatura_csv
                    st.session_state["csv_preview_rows"] = _construir_previa_rows(conteudo_csv, produtos)
                except Exception as exc:
                    st.error(f"Erro ao interpretar o CSV: {exc}")

            if not assinatura_csv:
                st.session_state.pop("csv_preview_sig", None)
                st.session_state.pop("csv_preview_rows", None)

            preview_rows: list[dict[str, Any]] = st.session_state.get("csv_preview_rows") or []
            if preview_rows:
                opcoes_mapeamento = ["(Não mapear / Criar novo)"] + nomes_produtos
                for row in preview_rows:
                    expr_i, tot_i, alert_i, _ = _avaliar_expressao_kg(
                        row.get("expr_ida", ""),
                        _to_float_seguro(row.get("total_ida_num")),
                        "Ida",
                        permitir_vazio_alerta=False,
                    )
                    row["expr_ida"] = expr_i
                    if tot_i is not None:
                        row["total_ida_num"] = tot_i
                        row["total_ida"] = _fmt_kg_ponto(tot_i)

                    expr_v, tot_v, alert_v, volta_vazia = _avaliar_expressao_kg(
                        row.get("expr_volta", ""),
                        _to_float_seguro(row.get("total_volta_num")),
                        "Volta",
                        permitir_vazio_alerta=True,
                        total_ida_ref=row.get("total_ida_num"),
                    )
                    row["expr_volta"] = "SEM DADO" if volta_vazia else expr_v
                    row["volta_vazia"] = volta_vazia
                    if tot_v is not None:
                        row["total_volta_num"] = tot_v
                        row["total_volta"] = "SEM DADO" if volta_vazia else _fmt_kg_ponto(tot_v)

                    alertas_kg = [a for a in (alert_i, alert_v) if a]
                    row["alerta_expr"] = " | ".join(alertas_kg)

                    mapeado = _limpar_texto_celula(row.get("mapeado_para")) or "(Não mapear / Criar novo)"
                    pid = mapa_nome_id.get(mapeado.lower())
                    row["produto_id"] = pid
                    if (
                        _limpar_texto_celula(row.get("origem")).upper() == "ERRO"
                        or "ERRO" in expr_i.upper()
                        or "ERRO" in expr_v.upper()
                        or tot_i is None
                        or tot_v is None
                    ):
                        row["status"] = "erro"
                    elif pid is None:
                        row["status"] = "não encontrado"
                    elif row.get("status") == "similar" and mapeado != row.get("origem"):
                        row["status"] = "similar"
                    else:
                        row["status"] = "ok"

                qtd_ok = sum(1 for r in preview_rows if r["status"] == "ok")
                qtd_sim = sum(1 for r in preview_rows if r["status"] == "similar")
                qtd_nf = sum(1 for r in preview_rows if r["status"] == "não encontrado")
                qtd_err = sum(1 for r in preview_rows if r["status"] == "erro")
                qtd_alert = sum(1 for r in preview_rows if r.get("alerta_expr"))
                qtd_volta_vazia = sum(
                    1
                    for r in preview_rows
                    if r.get("volta_vazia") and _to_float_seguro(r.get("total_ida_num")) > 0
                )

                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("OK", qtd_ok)
                m2.metric("Similar", qtd_sim)
                m3.metric("Não encontrado", qtd_nf)
                m4.metric("ERRO", qtd_err)
                m5.metric("Conferir conta", qtd_alert)

                if qtd_volta_vazia:
                    st.warning(
                        f"**{qtd_volta_vazia} linha(s) com volta sem dado (`SEM DADO`)** — "
                        "decida na coluna **Expressão Volta**: digite `0` se zerou ou informe o kg/expressão real."
                    )

                filtro_prev = st.radio(
                    "Conferência rápida",
                    [
                        "Todos",
                        "Mapear / Erro (similar, não encontrado, ERRO)",
                        "Só alertas de conta (- / decimal curto / volta vazia)",
                        "Só com movimento",
                    ],
                    horizontal=True,
                    key="filtro_previa_csv",
                )

                indices_visiveis: list[int] = []
                for idx_r, r in enumerate(preview_rows):
                    mov = (_to_float_seguro(r.get("total_ida_num")) != 0.0) or (
                        _to_float_seguro(r.get("total_volta_num")) != 0.0
                    )
                    if filtro_prev.startswith("Mapear / Erro") and r["status"] == "ok":
                        continue
                    if filtro_prev.startswith("Só alertas") and not bool(r.get("alerta_expr")):
                        continue
                    if filtro_prev.startswith("Só com movimento") and not mov:
                        continue
                    indices_visiveis.append(idx_r)

                cols_prev = [
                    "_row_id",
                    "status",
                    "origem",
                    "mapeado_para",
                    "expr_ida",
                    "total_ida",
                    "expr_volta",
                    "total_volta",
                    "custo_unit",
                    "venda_unit",
                    "obs",
                ]
                df_prev_view = (
                    pd.DataFrame([preview_rows[i] for i in indices_visiveis])[cols_prev]
                    if indices_visiveis
                    else pd.DataFrame(columns=cols_prev)
                )

                df_prev_edit = st.data_editor(
                    df_prev_view,
                    hide_index=True,
                    use_container_width=True,
                    key=f"editor_previa_csv_{st.session_state.get('csv_preview_sig', '')}",
                    column_config={
                        "_row_id": None,
                        "status": st.column_config.TextColumn("Status", disabled=True, width="small"),
                        "origem": st.column_config.TextColumn("Origem CSV", disabled=True),
                        "mapeado_para": st.column_config.SelectboxColumn(
                            "Mapear para produto",
                            options=opcoes_mapeamento,
                            required=True,
                        ),
                        "expr_ida": st.column_config.TextColumn("Expressão Ida"),
                        "total_ida": st.column_config.TextColumn("Total Ida", disabled=True, width="small"),
                        "expr_volta": st.column_config.TextColumn("Expressão Volta"),
                        "total_volta": st.column_config.TextColumn("Total Volta", disabled=True, width="small"),
                        "custo_unit": st.column_config.NumberColumn("Custo (R$)", min_value=0.0, step=0.5, format="%.2f"),
                        "venda_unit": st.column_config.NumberColumn("Venda (R$)", min_value=0.0, step=0.5, format="%.2f"),
                        "obs": st.column_config.TextColumn("Obs / Conferência", disabled=True),
                    },
                )

                mapa_prev = {int(r["_row_id"]): r for r in preview_rows}
                houve_mudanca = False
                for _, erow in df_prev_edit.iterrows():
                    rid = _to_int_seguro(erow.get("_row_id"), default=-1, minimo=-1)
                    if rid not in mapa_prev:
                        continue
                    alvo = mapa_prev[rid]
                    novo_map = _limpar_texto_celula(erow.get("mapeado_para")) or "(Não mapear / Criar novo)"
                    if novo_map != alvo["mapeado_para"]:
                        alvo["mapeado_para"] = novo_map
                        alvo["status"] = "ok" if novo_map in nomes_produtos else "não encontrado"
                        houve_mudanca = True

                    nova_expr_i = _limpar_texto_celula(erow.get("expr_ida"))
                    nova_expr_v = _limpar_texto_celula(erow.get("expr_volta"))
                    expr_i_ant = _limpar_texto_celula(alvo.get("expr_ida"))
                    expr_v_ant = _limpar_texto_celula(alvo.get("expr_volta"))

                    alvo["custo_unit"] = round(max(0.0, _to_float_seguro(erow.get("custo_unit"))), 2)
                    alvo["venda_unit"] = round(max(0.0, _to_float_seguro(erow.get("venda_unit"))), 2)

                    expr_i, tot_i, alert_i, _ = _avaliar_expressao_kg(
                        nova_expr_i, _to_float_seguro(alvo.get("total_ida_num")), "Ida", permitir_vazio_alerta=False
                    )
                    tot_i_ref = tot_i if tot_i is not None else _to_float_seguro(alvo.get("total_ida_num"))
                    expr_v, tot_v, alert_v, volta_vazia = _avaliar_expressao_kg(
                        nova_expr_v,
                        _to_float_seguro(alvo.get("total_volta_num")),
                        "Volta",
                        permitir_vazio_alerta=True,
                        total_ida_ref=tot_i_ref,
                    )

                    alvo["expr_ida"] = expr_i
                    alvo["expr_volta"] = "SEM DADO" if volta_vazia else expr_v
                    alvo["volta_vazia"] = volta_vazia
                    if tot_i is not None:
                        if tot_i != _to_float_seguro(alvo.get("total_ida_num")) or nova_expr_i != expr_i_ant:
                            houve_mudanca = True
                        alvo["total_ida_num"] = tot_i
                        alvo["total_ida"] = _fmt_kg_ponto(tot_i)
                    if tot_v is not None:
                        if (
                            tot_v != _to_float_seguro(alvo.get("total_volta_num"))
                            or alvo["expr_volta"] != expr_v_ant
                            or volta_vazia != bool(alvo.get("volta_vazia_ant"))
                        ):
                            houve_mudanca = True
                        alvo["volta_vazia_ant"] = volta_vazia
                        alvo["total_volta_num"] = tot_v
                        alvo["total_volta"] = "SEM DADO" if volta_vazia else _fmt_kg_ponto(tot_v)

                    alertas_kg = [a for a in (alert_i, alert_v) if a]
                    alvo["alerta_expr"] = " | ".join(alertas_kg)
                    obs_base = [
                        p
                        for p in _limpar_texto_celula(alvo.get("obs")).split(" | ")
                        if p and not p.startswith(("Ida:", "Volta:", "Volta sem valor"))
                    ]
                    alvo["obs"] = " | ".join(dict.fromkeys(obs_base + alertas_kg))

                st.session_state["csv_preview_rows"] = list(mapa_prev.values())
                if houve_mudanca:
                    st.rerun()

                c_ap1, c_ap2 = st.columns([2, 4])
                if c_ap1.button("Aplicar na grade", type="primary", use_container_width=True, key="btn_aplicar_csv"):
                    mapa_atual = {int(r["produto_id"]): dict(r) for r in st.session_state["grid_rows"]}
                    if modo_csv.startswith("Zerar"):
                        for item in mapa_atual.values():
                            item["ida_str"] = "0"
                            item["volta_str"] = "0"

                    aplicados = 0
                    ignorados = 0
                    aplicados_volta_vazia = 0
                    for r in st.session_state["csv_preview_rows"]:
                        nome_map = _limpar_texto_celula(r.get("mapeado_para"))
                        pid = mapa_nome_id.get(nome_map.lower())
                        if pid is None or r.get("status") == "erro":
                            ignorados += 1
                            continue
                        alvo = mapa_atual.get(pid)
                        if alvo is None:
                            ignorados += 1
                            continue

                        total_ida_final = _to_float_seguro(r.get("total_ida_num"))
                        total_volta_final = _to_float_seguro(r.get("total_volta_num"))
                        alvo["ida_str"] = _fmt_kg_ponto(total_ida_final)
                        alvo["volta_str"] = _fmt_kg_ponto(total_volta_final)
                        if r.get("volta_vazia"):
                            aplicados_volta_vazia += 1

                        custo_r = _to_float_seguro(r.get("custo_unit"))
                        venda_r = _to_float_seguro(r.get("venda_unit"))
                        if custo_r > 0:
                            alvo["custo_unit"] = custo_r
                        if venda_r > 0:
                            alvo["venda_unit"] = venda_r
                        aplicados += 1

                    st.session_state["grid_rows"] = list(mapa_atual.values())
                    extra_vazia = (
                        f" ({aplicados_volta_vazia} com volta SEM DADO assumida como 0.)"
                        if aplicados_volta_vazia
                        else ""
                    )
                    st.success(
                        f"{aplicados} item(ns) aplicado(s) na grade com totais calculados. ({ignorados} pendente(s)/ignorado(s).){extra_vazia}"
                    )
                    st.rerun()

                pendentes_csv = sum(
                    1
                    for r in st.session_state["csv_preview_rows"]
                    if mapa_nome_id.get(_limpar_texto_celula(r.get("mapeado_para")).lower()) is None
                    or r.get("status") == "erro"
                )
                if pendentes_csv:
                    c_ap2.caption(
                        f"Atenção: {pendentes_csv} linha(s) sem mapeamento ou com ERRO não serão aplicadas até mapear."
                    )

        # Cadastro de novo produto recolhido (uso eventual + anti-duplicidade)
        with st.expander("+ Cadastrar novo produto (evita duplicados)", expanded=False):
            nonce = int(st.session_state.get("novo_prod_nonce", 0))
            p1, p2, p3, p4 = st.columns([3, 1.2, 1.2, 1])
            novo_nome = p1.text_input("Nome do produto", key=f"novo_prod_nome_{nonce}")
            novo_custo = p2.number_input("Custo (R$)", min_value=0.0, step=0.5, key=f"novo_prod_custo_{nonce}")
            novo_venda = p3.number_input("Venda (R$)", min_value=0.0, step=0.5, key=f"novo_prod_venda_{nonce}")

            similares = _buscar_similares(novo_nome, produtos, limite=5) if novo_nome.strip() else []
            if similares:
                sug_txt = ", ".join(f"**{n}** ({int(s * 100)}%)" for n, s in similares)
                st.warning(f"Produtos parecidos já cadastrados: {sug_txt}. Confirme se realmente é um produto novo.")

            salvando_key = "salvando_novo_produto"
            if p4.button("Salvar", use_container_width=True, disabled=bool(st.session_state.get(salvando_key))):
                st.session_state[salvando_key] = True
                try:
                    if not novo_nome.strip():
                        st.warning("Digite o nome do produto antes de salvar.")
                    else:
                        pid_novo = add_produto_rapido(novo_nome, novo_custo, novo_venda)
                        st.session_state.pop("grid_key", None)
                        st.session_state["novo_prod_nonce"] = nonce + 1
                        st.session_state["novo_prod_msg"] = f"Produto '{novo_nome.strip()}' salvo (ID #{pid_novo})."
                        st.rerun()
                except ValueError as e:
                    st.error(str(e))
                except Exception as e:
                    st.error(f"Não foi possível salvar o produto: {e}")
                finally:
                    st.session_state[salvando_key] = False

            if msg_novo := st.session_state.pop("novo_prod_msg", None):
                st.success(msg_novo)

        # Grade principal (conferência geral de preços e fechamento)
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
                                "ida_str": _fmt_kg_ponto(_to_float_seguro(s["ida_kg"])),
                                "volta_str": _fmt_kg_ponto(_to_float_seguro(s["volta_kg"])),
                                "custo_unit": _to_float_seguro(s["custo_unit"]),
                                "venda_unit": _to_float_seguro(s["venda_unit"]),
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
                                "custo_unit": _to_float_seguro(custo),
                                "venda_unit": _to_float_seguro(venda),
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
            pid = _to_int_seguro(row.get("produto_id"), default=-1, minimo=-1)
            if pid in mapa_rows:
                mapa_rows[pid]["ida_str"] = _limpar_texto_celula(row.get("ida_str")) or "0"
                mapa_rows[pid]["volta_str"] = _limpar_texto_celula(row.get("volta_str")) or "0"
                mapa_rows[pid]["custo_unit"] = max(0.0, _to_float_seguro(row.get("custo_unit")))
                mapa_rows[pid]["venda_unit"] = max(0.0, _to_float_seguro(row.get("venda_unit")))
        st.session_state["grid_rows"] = list(mapa_rows.values())

        # Slot interno: alertas da grade principal aparecem logo abaixo da tabela
        alertas_grade_slot = st.empty()

    itens_parseados: list[dict[str, Any]] = []
    erros_parse: list[str] = []
    for r in st.session_state["grid_rows"]:
        try:
            ida_val = parse_soma_kg(r["ida_str"])
            volta_val = parse_soma_kg(r["volta_str"])
        except ValueError as e:
            erros_parse.append(f"{r['produto_nome']}: {e}")
            ida_val, volta_val = 0.0, 0.0
        itens_parseados.append(
            {
                "produto_id": int(r["produto_id"]),
                "produto_nome": str(r["produto_nome"]),
                "ida_kg": ida_val,
                "volta_kg": volta_val,
                "custo_unit": max(0.0, _to_float_seguro(r.get("custo_unit"))),
                "venda_unit": max(0.0, _to_float_seguro(r.get("venda_unit"))),
            }
        )
    for err in erros_parse:
        st.error(f"Corrija na grade: {err}")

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
                "Cartão (R$)", min_value=0.0, step=10.0, value=_to_float_seguro(cab_ant.get("entrada_cartao"))
            )
            entrada_pix = m2.number_input(
                "Pix (R$)", min_value=0.0, step=10.0, value=_to_float_seguro(cab_ant.get("entrada_pix"))
            )
            taxa_cartao_pct = m3.number_input(
                "Taxa Cartão (%)",
                min_value=0.0,
                max_value=20.0,
                step=0.1,
                value=_to_float_seguro(
                    cab_ant.get("taxa_cartao_pct"), _to_float_seguro(local_obj.get("taxa_cartao_padrao"))
                ),
            )

            contado_default = _to_float_seguro(
                cab_ant.get("entrada_dinheiro_contado", cab_ant.get("entrada_dinheiro"))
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
                    [{"descricao": "Acerto anterior", "valor": _to_float_seguro(cab_ant.get("entrada_acertos"))}]
                    if _to_float_seguro(cab_ant.get("entrada_acertos")) != 0.0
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
            comb_qtd = _to_int_seguro(
                g1.number_input(
                    "Combustível (viagens)",
                    min_value=0,
                    step=1,
                    format="%d",
                    value=_to_int_seguro(cab_ant.get("comb_qtd"), 0, 0),
                ),
                default=0,
                minimo=0,
            )
            comb_val = g2.number_input(
                "Valor/viagem (R$)",
                min_value=0.0,
                step=5.0,
                value=_to_float_seguro(cab_ant.get("comb_valor_unit"), 100.0),
            )
            g3, g4 = st.columns(2)
            gelo_qtd = _to_int_seguro(
                g3.number_input(
                    "Gelo (caixas)",
                    min_value=0,
                    step=1,
                    format="%d",
                    value=_to_int_seguro(cab_ant.get("gelo_qtd"), 0, 0),
                ),
                default=0,
                minimo=0,
            )
            gelo_val = g4.number_input(
                "Valor/caixa gelo (R$)",
                min_value=0.0,
                step=0.5,
                value=_to_float_seguro(cab_ant.get("gelo_valor_unit"), 9.0),
            )

            d1, d2, d3 = st.columns(3)
            desp_embalagem = d1.number_input(
                "Embalagem (R$)", min_value=0.0, step=5.0, value=_to_float_seguro(cab_ant.get("desp_embalagem"))
            )
            desp_almoco = d2.number_input(
                "Almoço / Café (R$)", min_value=0.0, step=5.0, value=_to_float_seguro(cab_ant.get("desp_almoco"))
            )
            desp_outros = d3.number_input(
                "Outros (R$)", min_value=0.0, step=5.0, value=_to_float_seguro(cab_ant.get("desp_outros"))
            )

            st.caption("Mão de obra")
            mo_base_raw = (
                dados_carregados["mao_de_obra"]
                if dados_carregados and dados_carregados.get("mao_de_obra")
                else [{"nome_pessoa": "", "quantidade": 1, "valor": 150.0}]
            )
            mo_base = [
                {
                    "nome_pessoa": _limpar_texto_celula(m.get("nome_pessoa")),
                    "quantidade": _to_int_seguro(m.get("quantidade"), 1, 1),
                    "valor": max(0.0, _to_float_seguro(m.get("valor"))),
                }
                for m in mo_base_raw
            ] or [{"nome_pessoa": "", "quantidade": 1, "valor": 150.0}]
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
            mao_de_obra = _normalizar_mao_de_obra(df_mo.to_dict(orient="records"))

        with st.container(border=True):
            st.markdown("### 5. Repartição e Observações")
            incluir_rep_pdf = st.checkbox("Incluir repartição na impressão de 1 folha", value=True)
            rep_base_raw = (
                dados_carregados["reparticoes"]
                if dados_carregados and dados_carregados.get("reparticoes")
                else [{"destino": "Sócio 1", "percentual": 50.0}, {"destino": "Sócio 2", "percentual": 50.0}]
            )
            rep_base = [
                {
                    "destino": _limpar_texto_celula(r.get("destino")) or "Sócio",
                    "percentual": max(0.0, _to_float_seguro(r.get("percentual"))),
                }
                for r in rep_base_raw
            ] or [{"destino": "Sócio 1", "percentual": 50.0}, {"destino": "Sócio 2", "percentual": 50.0}]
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
            reparticoes = _normalizar_reparticoes(df_rep.to_dict(orient="records"))
            alerta_rep_interno = st.empty()
            observacoes = st.text_area("Observações", value=_limpar_texto_celula(cab_ant.get("observacoes")), height=70)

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

    alertas_finais: list[str] = list(resumo.alertas_itens or [])
    for it in itens_parseados:
        nome = str(it.get("produto_nome") or "Item")
        ida_v = _to_float_seguro(it.get("ida_kg"))
        volta_v = _to_float_seguro(it.get("volta_kg"))
        custo_v = _to_float_seguro(it.get("custo_unit"))
        venda_v = _to_float_seguro(it.get("venda_unit"))

        if volta_v > ida_v and not any(
            nome.lower() in a.lower() and "volta" in a.lower() for a in alertas_finais
        ):
            alertas_finais.append(
                f"{nome}: Volta ({_fmt_kg_ponto(volta_v)} kg) maior que Ida ({_fmt_kg_ponto(ida_v)} kg)."
            )
        if venda_v > 0 and custo_v > venda_v:
            alertas_finais.append(
                f"{nome}: Custo ({_brl(custo_v)}) maior que Venda ({_brl(venda_v)})."
            )

    if alertas_finais:
        with alertas_grade_slot.container():
            for alerta in dict.fromkeys(alertas_finais):
                st.warning(alerta)

    if abs(resumo.soma_reparticao_pct - 100.0) > 0.01 and reparticoes:
        alerta_rep_interno.warning(
            f"A soma da repartição está em {resumo.soma_reparticao_pct:.1f}% (ideal: 100%)."
        )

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
            f"Retorno (volta): {_fmt_kg_ponto(resumo.total_volta_kg)} kg ({_brl(resumo.estoque_volta_estimado)})"
        )

    b1, b2, b3 = st.columns(3)
    if b1.button("Salvar Fechamento + Backup", type="primary", use_container_width=True):
        if erros_parse:
            st.error("Corrija as expressões inválidas na grade antes de salvar o fechamento.")
        else:
            try:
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
                try:
                    criar_backup_db()
                    st.success(f"Fechamento #{novo_id} salvo e backup criado.")
                except Exception as exc_bkp:
                    st.warning(f"Fechamento #{novo_id} salvo, mas o backup automático falhou: {exc_bkp}")
                st.session_state["fechamento_id_ativo"] = novo_id
                st.session_state.pop("fech_local_sync", None)
            except Exception as exc:
                st.error(f"Não foi possível salvar o fechamento: {exc}")

    if b2.button("Novo Fechamento (Limpar)", use_container_width=True):
        st.session_state.pop("fechamento_id_ativo", None)
        st.session_state.pop("grid_key", None)
        st.session_state.pop("fech_local_sync", None)
        st.rerun()

    try:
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
    except Exception as exc:
        b3.button("Exportar 1 Folha (HTML/PDF)", disabled=True, use_container_width=True)
        st.warning(f"Exportação HTML indisponível no momento: {exc}")