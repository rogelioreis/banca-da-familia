from __future__ import annotations

import base64
import html
from datetime import datetime
from pathlib import Path
from typing import Any

from core.calculations import ResumoFechamento
from core.paths import RESOURCE_DIR

ROTULOS_DEDUCAO: dict[str, str] = {
    "troco_ida": "Troco",
    "recebimento_anterior": "Fiado anterior",
    "devolucao": "Devolução",
    "outros": "Outros",
}


def _resolver_logo() -> Path | None:
    candidatos = [
        RESOURCE_DIR / "assets" / "logo_banca.png",
        Path(__file__).resolve().parent.parent / "assets" / "logo_banca.png",
    ]
    for p in candidatos:
        if p.exists():
            return p
    return None


def _pct_br(val: float, casas: int = 2) -> str:
    return f"{val:.{casas}f}".replace(".", ",") + "%"


def _logo_img_tag() -> str:
    logo = _resolver_logo()
    if not logo:
        return ""
    b64 = base64.b64encode(logo.read_bytes()).decode("ascii")
    return (
        f'<img src="data:image/png;base64,{b64}" alt="Banca da Família" '
        f'class="brand-logo" />'
    )


def _brl(val: float) -> str:
    s = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def _fmt_data_br(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(iso_str).strftime("%d/%m/%Y")
    except Exception:
        return iso_str


def gerar_html_impressao_1_folha(
    cabecalho: dict[str, Any],
    itens_calc: list[dict[str, Any]],
    resumo: ResumoFechamento,
    incluir_reparticao: bool = True,
) -> str:
    ativos = [i for i in itens_calc if i.get("ativo_no_dia")]

    margens_ativas = [float(i.get("margem_pct", 0.0) or 0.0) for i in ativos]
    media_margem_produtos = (sum(margens_ativas) / len(margens_ativas)) if margens_ativas else 0.0

    linhas_html = []
    for i in ativos:
        margem_val = float(i.get("margem_pct", 0.0) or 0.0)
        lucro_val = float(i.get("lucro_item", 0.0) or 0.0)
        cls_lucro = "lucro-neg" if lucro_val < 0 else "lucro-pos"
        linhas_html.append(
            "<tr>"
            f"<td class='prod'>{html.escape(str(i['produto_nome']))}</td>"
            f"<td class='num kg'>{i['ida_kg']:.2f}</td>"
            f"<td class='num kg'>{i['volta_kg']:.2f}</td>"
            f"<td class='num kg-bold'><b>{i['vendido_kg']:.2f}</b></td>"
            f"<td class='num custo'>{_brl(float(i['custo_unit']))}</td>"
            f"<td class='num custo'>{_brl(float(i['soma_custos']))}</td>"
            f"<td class='num venda'>{_brl(float(i['venda_unit']))}</td>"
            f"<td class='num bruto'><b>{_brl(float(i['total_bruto']))}</b></td>"
            f"<td class='num {cls_lucro}'><b>{_brl(lucro_val)}</b></td>"
            f"<td class='num marg'>{_pct_br(margem_val, 2)}</td>"
            "</tr>"
        )

    mao_de_obra_lista = cabecalho.get("mao_de_obra") or []
    linhas_mo = []
    for mo in mao_de_obra_lista:
        nome = str(mo.get("nome_pessoa", "")).strip()
        qtd = max(1, int(mo.get("quantidade", 1) or 1))
        val = float(mo.get("valor", 0.0) or 0.0)
        if nome or val > 0:
            sub = qtd * val
            linhas_mo.append(
                f"<div class='linha'><span>{html.escape(nome or 'Sem nome')} ({qtd}x {_brl(val)})</span><b>{_brl(sub)}</b></div>"
            )
    mo_detalhe_html = (
        "".join(linhas_mo)
        if linhas_mo
        else "<div class='linha'><span>Sem registro</span><b>R$ 0,00</b></div>"
    )

    deducoes_lista = cabecalho.get("deducoes_dinheiro") or []
    saidas_din_lista = cabecalho.get("saidas_dinheiro") or []
    acertos_lista = cabecalho.get("acertos") or []

    ded_itens = []
    total_ded_din = 0.0
    for d in deducoes_lista:
        val = float(d.get("valor", 0.0) or 0.0)
        tipo = str(d.get("tipo", "outros")).strip()
        rotulo = ROTULOS_DEDUCAO.get(tipo, "Outros")
        desc = str(d.get("descricao", "") or "").strip()
        if desc or val > 0:
            total_ded_din += max(0.0, val)
            label = f"{rotulo} — {desc}" if desc else rotulo
            ded_itens.append(
                f"<div class='linha sub-linha'><span>− {html.escape(label)}</span><b>{_brl(val)}</b></div>"
            )

    sai_itens = []
    total_sai_din = 0.0
    for s in saidas_din_lista:
        val = float(s.get("valor", 0.0) or 0.0)
        desc = str(s.get("descricao", "") or "").strip()
        if desc or val > 0:
            total_sai_din += max(0.0, val)
            sai_itens.append(
                f"<div class='linha sub-linha'><span>+ {html.escape(desc or 'Saída')}</span><b>{_brl(val)}</b></div>"
            )

    acertos_itens = []
    total_acertos = 0.0
    for a in acertos_lista:
        val = float(a.get("valor", 0.0) or 0.0)
        desc = str(a.get("descricao", "") or "").strip()
        if desc or val != 0.0:
            total_acertos += val
            acertos_itens.append(
                f"<div class='linha sub-linha'><span>{html.escape(desc or 'Acerto / Fiado')}</span><b>{_brl(val)}</b></div>"
            )
    if not acertos_itens:
        acertos_total_cab = float(cabecalho.get("entrada_acertos", 0.0) or 0.0)
        if acertos_total_cab != 0.0:
            total_acertos = acertos_total_cab

    dinheiro_liq = float(cabecalho.get("entrada_dinheiro", 0.0) or 0.0)
    dinheiro_contado_raw = cabecalho.get("entrada_dinheiro_contado")
    tem_conciliacao_din = (
        dinheiro_contado_raw is not None
        and (float(dinheiro_contado_raw or 0.0) > 0 or bool(ded_itens) or bool(sai_itens))
    )
    dinheiro_contado = float(dinheiro_contado_raw or 0.0)

    conciliacao_din_html = ""
    if tem_conciliacao_din:
        conciliacao_din_html = (
            f"<div class='linha sub-linha'><span>Contado em papel</span><b>{_brl(dinheiro_contado)}</b></div>"
            + "".join(ded_itens)
            + (
                f"<div class='linha sub-linha'><span>Subtotal abatimentos</span><b>− {_brl(total_ded_din)}</b></div>"
                if ded_itens
                else ""
            )
            + "".join(sai_itens)
            + (
                f"<div class='linha sub-linha'><span>Subtotal saídas espécie</span><b>+ {_brl(total_sai_din)}</b></div>"
                if sai_itens
                else ""
            )
        )

    acertos_html = ""
    if acertos_itens or total_acertos != 0.0:
        acertos_html = (
            f"<div class='linha'><span>Acertos / Fiado</span><b>{_brl(total_acertos)}</b></div>"
            + "".join(acertos_itens)
        )

    obs_texto = str(cabecalho.get("observacoes", "")).strip()
    obs_html = ""
    if obs_texto:
        obs_html = (
            f"<div class='box obs-box'>"
            f"<div class='box-title'>Observações</div>"
            f"<div class='obs-text'>{html.escape(obs_texto)}</div>"
            f"</div>"
        )

    reparticao_html = ""
    tem_rep = bool(incluir_reparticao and resumo.reparticoes_calculadas)
    if tem_rep:
        cards = "".join(
            f"<div class='rep-item'><span>{html.escape(str(r['destino']))} ({_pct_br(float(r['percentual']), 1)})</span>"
            f"<b>{_brl(float(r['valor']))}</b></div>"
            for r in resumo.reparticoes_calculadas
        )
        reparticao_html = (
            f"<div class='box box-rep'>"
            f"<div class='box-title'>Repartição da Sociedade (sobre Lucro Real)</div>"
            f"<div class='rep-grid'>{cards}</div>"
            f"</div>"
        )

    footer_html = ""
    if obs_html and reparticao_html:
        footer_html = f"<div class='footer-split'>{reparticao_html}{obs_html}</div>"
    elif reparticao_html:
        footer_html = f"<div class='footer-full'>{reparticao_html}</div>"
    elif obs_html:
        footer_html = f"<div class='footer-full'>{obs_html}</div>"

    local_nome = html.escape(str(cabecalho.get("local_nome", "")))
    periodo = f"{_fmt_data_br(str(cabecalho.get('data_inicio', '')))} a {_fmt_data_br(str(cabecalho.get('data_fim', '')))}"
    status = html.escape(str(cabecalho.get("status", "rascunho")).upper())
    logo_html = _logo_img_tag()

    base_pct = resumo.total_bruto if resumo.total_bruto > 0 else 0.0
    desp_pct = (resumo.total_despesas / base_pct * 100.0) if base_pct > 0 else 0.0
    aparente_pct = (resumo.lucro_aparente / base_pct * 100.0) if base_pct > 0 else 0.0
    liquida_pct = (resumo.lucro_real / base_pct * 100.0) if base_pct > 0 else 0.0
    margem_ponderada_pct = float(resumo.margem_itens_pct)

    dif_cls = "alerta" if resumo.diferenca_caixa < -50 else "neutro"

    # Densidade inicial por volume de linhas para já nascer equilibrado
    peso_linhas = (
        len(ativos)
        + len(linhas_mo)
        + len(ded_itens)
        + len(sai_itens)
        + len(acertos_itens)
        + (2 if obs_texto else 0)
        + (2 if tem_rep else 0)
    )
    if peso_linhas >= 36:
        density_cls = "density-tight"
    elif peso_linhas >= 24:
        density_cls = "density-compact"
    else:
        density_cls = "density-normal"

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<title>Fechamento - {local_nome}</title>
<style>
  @page {{ size: A4 landscape; margin: 4.5mm; }}
  *, *::before, *::after {{ box-sizing: border-box; font-family: "Segoe UI", Arial, Helvetica, sans-serif; }}
  html, body {{ margin: 0; padding: 0; color: #0f172a; background: #fff; }}
  .no-print {{ margin-bottom: 8px; }}
  @media print {{ .no-print {{ display: none !important; }} }}

  .sheet {{
    width: 100%;
    transform-origin: top left;
  }}

  .header {{
    display: flex; justify-content: space-between; align-items: center;
    border-bottom: 2px solid #0f172a; padding-bottom: 5px; margin-bottom: 6px;
  }}
  .brand {{ display: flex; align-items: center; }}
  .brand-logo {{ height: 46px; width: auto; border-radius: 7px; margin-right: 10px; object-fit: contain; }}
  .header h1 {{ margin: 0; font-size: 16px; letter-spacing: -0.2px; }}
  .meta {{ font-size: 10px; color: #334155; margin-top: 1px; }}
  .meta-right {{ text-align: right; font-size: 10.5px; color: #1e293b; }}

  .kpis {{
    display: grid; grid-template-columns: repeat(6, 1fr); gap: 6px; margin-bottom: 6px;
  }}
  .kpi {{
    border: 1px solid #cbd5e1; border-top: 3.5px solid #334155;
    border-radius: 6px; padding: 5px 7px; background: #f8fafc;
  }}
  .kpi.bruto {{ border-top-color: #0284c7; background: #f0f9ff; }}
  .kpi.caixa {{ border-top-color: #2563eb; background: #eff6ff; }}
  .kpi.alerta {{ border-top-color: #dc2626; background: #fef2f2; border-color: #fca5a5; }}
  .kpi.neutro {{ border-top-color: #64748b; }}
  .kpi.desp {{ border-top-color: #d97706; background: #fffbeb; }}
  .kpi.aparente {{ border-top-color: #7c3aed; background: #f5f3ff; }}
  .kpi.destaque {{ border-top-color: #059669; background: #ecfdf5; border-color: #6ee7b7; }}
  .kpi .lbl {{ font-size: 8.5px; font-weight: 700; text-transform: uppercase; color: #475569; }}
  .kpi .val {{ font-size: 12.5px; font-weight: 800; margin-top: 1px; }}
  .kpi .pct {{ font-size: 9.5px; font-weight: 700; margin-left: 3px; color: #047857; }}
  .kpi .pct-warn {{ font-size: 9.5px; font-weight: 700; margin-left: 3px; color: #b45309; }}

  .margin-strip {{
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px;
    border: 1px solid #cbd5e1; border-radius: 6px; padding: 5px 9px;
    background: #f1f5f9; margin-bottom: 6px; font-size: 10px;
  }}
  .margin-strip b {{ color: #0f172a; }}

  .layout {{
    display: grid; grid-template-columns: 2.7fr 1fr; gap: 8px; align-items: start;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 9.6px; }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; page-break-inside: avoid; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 3px 5px; line-height: 1.2; }}
  th {{
    background: #0f172a; color: #fff; text-align: left;
    font-size: 9px; font-weight: 700; letter-spacing: 0.2px;
  }}
  th.num, td.num {{ text-align: right; white-space: nowrap; }}
  tbody tr:nth-child(even) {{ background: #f8fafc; }}

  td.prod {{ font-weight: 600; color: #0f172a; }}
  td.kg {{ background: rgba(2, 132, 199, 0.05); }}
  td.kg-bold {{ background: rgba(2, 132, 199, 0.12); color: #0369a1; }}
  td.custo {{ background: rgba(217, 119, 6, 0.06); color: #78350f; }}
  td.venda {{ background: rgba(15, 23, 42, 0.03); }}
  td.bruto {{ background: rgba(5, 150, 105, 0.08); color: #065f46; }}
  td.lucro-pos {{ background: rgba(5, 150, 105, 0.14); color: #047857; }}
  td.lucro-neg {{ background: rgba(220, 38, 38, 0.14); color: #b91c1c; }}
  td.marg {{ background: rgba(124, 58, 237, 0.09); color: #5b21b6; font-weight: 700; }}

  tfoot td {{
    background: #e2e8f0; font-weight: 800; font-size: 9.9px;
    border-top: 2px solid #0f172a;
  }}
  tfoot td.marg-media {{ background: #ede9fe; color: #4c1d95; }}

  .side {{ display: flex; flex-direction: column; gap: 6px; }}
  .box {{
    border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 8px;
    background: #fff; break-inside: avoid; page-break-inside: avoid;
  }}
  .box-title {{
    font-weight: 800; font-size: 10px; margin-bottom: 3px;
    border-bottom: 1.5px solid #e2e8f0; padding-bottom: 2px; color: #0f172a;
  }}
  .box-ent {{ border-left: 4px solid #2563eb; }}
  .box-mo {{ border-left: 4px solid #7c3aed; }}
  .box-desp {{ border-left: 4px solid #d97706; }}
  .box-est {{ border-left: 4px solid #0284c7; }}
  .box-rep {{ border-left: 4px solid #059669; }}
  .obs-box {{ border-left: 4px solid #475569; }}
  .obs-text {{ font-size: 9.6px; color: #1e293b; white-space: pre-wrap; line-height: 1.3; }}

  .linha {{
    display: flex; justify-content: space-between; gap: 6px;
    margin: 2px 0; font-size: 9.4px; line-height: 1.2;
  }}
  .sub-linha {{
    font-size: 8.5px; color: #475569; margin: 0.5px 0 0.5px 5px;
  }}
  .rep-grid {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .rep-item {{
    border: 1px solid #94a3b8; border-radius: 5px;
    padding: 4px 8px; background: #f8fafc; font-size: 9.8px;
  }}

  .footer-full {{ margin-top: 6px; break-inside: avoid; page-break-inside: avoid; }}
  .footer-split {{
    display: grid; grid-template-columns: 1.35fr 1fr; gap: 8px;
    margin-top: 6px; align-items: stretch;
    break-inside: avoid; page-break-inside: avoid;
  }}

  /* Densidade por volume de dados */
  .sheet.density-compact table {{ font-size: 8.9px; }}
  .sheet.density-compact th, .sheet.density-compact td {{ padding: 2.3px 4px; }}
  .sheet.density-compact .linha {{ font-size: 8.9px; margin: 1.4px 0; }}
  .sheet.density-compact .sub-linha {{ font-size: 8px; }}
  .sheet.density-compact .brand-logo {{ height: 40px; }}

  .sheet.density-tight table {{ font-size: 8.2px; }}
  .sheet.density-tight th, .sheet.density-tight td {{ padding: 1.7px 3.5px; }}
  .sheet.density-tight .header h1 {{ font-size: 14.5px; }}
  .sheet.density-tight .kpi .val {{ font-size: 11.2px; }}
  .sheet.density-tight .box {{ padding: 4.5px 7px; }}
  .sheet.density-tight .linha {{ font-size: 8.3px; margin: 1px 0; }}
  .sheet.density-tight .sub-linha {{ font-size: 7.5px; }}
  .sheet.density-tight .brand-logo {{ height: 36px; }}
</style>
</head>
<body>
  <div class="no-print">
    <button onclick="ajustarEscalaUmaPagina(); window.print();" style="padding:7px 16px;font-weight:bold;cursor:pointer;">
      Imprimir / Salvar PDF
    </button>
  </div>

  <div class="sheet {density_cls}" id="sheet">
    <div class="header">
      <div class="brand">
        {logo_html}
        <div>
          <h1>Banca da Família — Fechamento ({local_nome})</h1>
          <div class="meta">Período: <b>{periodo}</b> | Status: <b>{status}</b></div>
        </div>
      </div>
      <div class="meta-right">
        Itens ativos: <b>{len(ativos)}</b><br/>
        Vendido total: <b>{resumo.total_vendido_kg:.2f} kg</b>
      </div>
    </div>

    <div class="kpis">
      <div class="kpi bruto">
        <div class="lbl">Total Bruto</div>
        <div class="val">{_brl(resumo.total_bruto)}</div>
      </div>
      <div class="kpi caixa">
        <div class="lbl">Caixa Real</div>
        <div class="val">{_brl(resumo.caixa_real)}</div>
      </div>
      <div class="kpi {dif_cls}">
        <div class="lbl">Diferença Caixa</div>
        <div class="val">{_brl(resumo.diferenca_caixa)}</div>
      </div>
      <div class="kpi desp">
        <div class="lbl">Total Despesas</div>
        <div class="val">{_brl(resumo.total_despesas)}<span class="pct-warn">({_pct_br(desp_pct, 2)})</span></div>
      </div>
      <div class="kpi aparente">
        <div class="lbl">Lucro Aparente</div>
        <div class="val">{_brl(resumo.lucro_aparente)}<span class="pct">({_pct_br(aparente_pct, 2)})</span></div>
      </div>
      <div class="kpi destaque">
        <div class="lbl">Lucro Real</div>
        <div class="val">{_brl(resumo.lucro_real)}<span class="pct">({_pct_br(liquida_pct, 2)})</span></div>
      </div>
    </div>

    <div class="margin-strip">
      <span>Média simples das margens (precificação): <b>{_pct_br(media_margem_produtos, 2)}</b></span>
      <span>Margem ponderada dos itens: <b>{_pct_br(margem_ponderada_pct, 2)}</b></span>
      <span>% Lucro Aparente / Bruto: <b>{_pct_br(aparente_pct, 2)}</b></span>
      <span>% Margem Líquida Real / Bruto: <b>{_pct_br(liquida_pct, 2)}</b></span>
    </div>

    <div class="layout">
      <div>
        <table>
          <thead>
            <tr>
              <th>Produto</th>
              <th class="num">Ida</th>
              <th class="num">Volta</th>
              <th class="num">Vend.</th>
              <th class="num">Custo</th>
              <th class="num">S.Custo</th>
              <th class="num">Venda</th>
              <th class="num">Bruto</th>
              <th class="num">Lucro</th>
              <th class="num">Marg.</th>
            </tr>
          </thead>
          <tbody>{''.join(linhas_html)}</tbody>
          <tfoot>
            <tr>
              <td>TOTAL</td>
              <td class="num">{resumo.total_ida_kg:.2f}</td>
              <td class="num">{resumo.total_volta_kg:.2f}</td>
              <td class="num">{resumo.total_vendido_kg:.2f}</td>
              <td class="num">-</td>
              <td class="num">{_brl(resumo.total_custo_itens)}</td>
              <td class="num">-</td>
              <td class="num">{_brl(resumo.total_bruto)}</td>
              <td class="num">{_brl(resumo.lucro_bruto_itens)}</td>
              <td class="num marg-media" title="Média simples das margens dos itens ativos">{_pct_br(media_margem_produtos, 2)}</td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div class="side">
        <div class="box box-ent">
          <div class="box-title">Entradas (Caixa)</div>
          <div class="linha"><span>Cartão</span><b>{_brl(float(cabecalho.get('entrada_cartao', 0.0)))}</b></div>
          <div class="linha"><span>Dinheiro (líquido)</span><b>{_brl(dinheiro_liq)}</b></div>
          {conciliacao_din_html}
          <div class="linha"><span>Pix</span><b>{_brl(float(cabecalho.get('entrada_pix', 0.0)))}</b></div>
          {acertos_html}
        </div>
        <div class="box box-mo">
          <div class="box-title">Mão de Obra</div>
          {mo_detalhe_html}
        </div>
        <div class="box box-desp">
          <div class="box-title">Outras Saídas / Despesas</div>
          <div class="linha"><span>Combustível ({int(cabecalho.get('comb_qtd', 0))}x)</span><b>{_brl(resumo.total_combustivel)}</b></div>
          <div class="linha"><span>Gelo ({int(cabecalho.get('gelo_qtd', 0))}x)</span><b>{_brl(resumo.total_gelo)}</b></div>
          <div class="linha"><span>Taxa Cartão ({_pct_br(float(cabecalho.get('taxa_cartao_pct', 0.0)), 1)})</span><b>{_brl(resumo.taxa_cartao_valor)}</b></div>
          <div class="linha"><span>Embalagem</span><b>{_brl(float(cabecalho.get('desp_embalagem', 0.0)))}</b></div>
          <div class="linha"><span>Almoço/Café</span><b>{_brl(float(cabecalho.get('desp_almoco', 0.0)))}</b></div>
          <div class="linha"><span>Outros</span><b>{_brl(float(cabecalho.get('desp_outros', 0.0)))}</b></div>
        </div>
        <div class="box box-est">
          <div class="box-title">Capital em Depósito (Volta)</div>
          <div class="linha"><span>Volta total</span><b>{resumo.total_volta_kg:.2f} kg</b></div>
          <div class="linha"><span>Est. empatado</span><b>{_brl(resumo.estoque_volta_estimado)}</b></div>
        </div>
      </div>
    </div>

    {footer_html}
  </div>

  <script>
    function ajustarEscalaUmaPagina() {{
      const sheet = document.getElementById("sheet");
      if (!sheet) return;
      sheet.style.zoom = "1";
      // Altura útil aproximada de A4 paisagem (210mm - 2*4.5mm = 201mm ≈ 760px a 96dpi)
      const alturaUtilPx = 740;
      const alturaAtual = sheet.scrollHeight;
      if (alturaAtual > alturaUtilPx) {{
        const fator = Math.max(0.62, Math.min(1.0, alturaUtilPx / alturaAtual));
        sheet.style.zoom = fator.toFixed(3);
      }}
    }}
    window.addEventListener("DOMContentLoaded", ajustarEscalaUmaPagina);
    window.addEventListener("beforeprint", ajustarEscalaUmaPagina);
  </script>
</body>
</html>
"""