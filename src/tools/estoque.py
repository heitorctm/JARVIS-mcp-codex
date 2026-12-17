#!/usr/bin/env python3
"""Tool de estoque — UM relatório Markdown, depósito-first, sobre mart_estoque.

A tool devolve um relatório MD estático (sempre o mesmo formato), organizado POR DEPÓSITO:
um resumo do depósito (saúde + onde o capital travou) seguido do detalhe dos itens em duas
tabelas (posição & demanda / giro & saúde) e uma análise por REGRAS (determinística, sem LLM).

Granularidade SEMPRE item × depósito individual — nunca soma depósitos (cada depósito tem giro
próprio). Agregações por filial/curva/etc. e a série de posição diária de valor por depósito
(fato_posicao_estoque_diaria — "quanto de valor eu tinha no estoque em [data]") ficam por conta
do `executar_select`.

A montagem do relatório vive em `montar_relatorio_md` (função pura, reutilizada pela exportação
em PDF). A tool ganhou a flag `exportar_pdf` — quando True, entrega o MESMO relatório em PDF por
arquivo local (import lazy/guardado: quando o pacote `export/` não está disponível, a
flag cai num fallback amigável e o corpo do relatório segue idêntico ao do conector).
"""
import os
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Ordem e rótulos do farol (do "falta" ao "sobra"); base da cobertura = 90 dias.
_FAROIS = ["critico", "ponto de pedir", "controlado", "sobre-estoque", "sem giro"]
_EMOJI = {
    "critico": "🔴", "ponto de pedir": "🟡", "controlado": "🔵",
    "sobre-estoque": "⚫", "sem giro": "⚪",
}
_ROTULO_RESUMO = {
    "critico": "🔴 critico / em ruptura", "ponto de pedir": "🟡 ponto de pedir",
    "controlado": "🔵 controlado", "sobre-estoque": "⚫ sobre-estoque",
    "sem giro": "⚪ sem giro (parado c/ estoque)",
}
_LEGENDA = ("**Legenda do farol:** 🔴 critico (<0,1d) · 🟡 ponto de pedir (0,1–2d) · "
            "🔵 controlado (2–20d) · ⚫ sobre-estoque (>20d) · ⚪ sem giro (sem venda em 90d)")

_TOP_ANALISE = 5      # máx. de itens listados por seção de análise
_PISO_GIRO = 5.0      # giro/dia 90d mínimo p/ entrar na análise de tendência (evita ruído)


def _split_csv(s: str) -> List[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _in(values: List[str]) -> str:
    """Placeholders parametrizados p/ IN (...) — só conta '?', nenhum dado interpolado."""
    return "(" + ",".join("?" * len(values)) + ")"


def _n(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _fmt(v: Any, dec: int = 0) -> str:
    """Número em pt-BR: milhar '.', decimal ','."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    s = f"{n:,.{dec}f}"  # ex.: '1,234.50'
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _er(v: Any) -> str:
    n = _n(v)
    return ("+" if n >= 0 else "-") + _fmt(abs(n), 0)


def _valor(row: Dict[str, Any]) -> str:
    # Trio renomeado em jul/2026 (deploy casado com JARVIS-dbt fato_estoque): custo, não preço.
    if str(row.get("custo_xml_confiavel")) == "sim" and row.get("valor_estoque_a_custo_xml") is not None:
        return _fmt(row["valor_estoque_a_custo_xml"], 2)
    return "—"


def _item_cell(row: Dict[str, Any]) -> str:
    return f"**{row['codigo_item']}** · {row['nome_item']}"


def montar_relatorio_md(
    filtro_deposito: str = "",
    filtro_item: str = "",
    filtro_curva_abc: str = "",
    top: int = 50,
    incluir_oferta_pdf: bool = True,
) -> str:
    """Monta o relatório de estoque em Markdown (função pura, reutilizável).

    É o gerador único usado tanto pela tool `estoque` (retorno normal) quanto pela exportação
    em PDF. `incluir_oferta_pdf` adiciona, ao fim, a linha que oferece o PDF — só quando o
    export está configurado (`EXPORT_SHAREPOINT_FOLDER_URL`), então não aparece no MCP dev.
    """
    deps = _split_csv(filtro_deposito)
    itens = _split_csv(filtro_item)
    if not deps and not itens:
        raise ValueError("Informe ao menos filtro_deposito ou filtro_item (a análise é item × depósito).")
    top_n = max(1, min(int(top), 1000))

    # ── escopo de depósitos ───────────────────────────────────────────────
    if deps:
        scope_deps = deps
    else:
        rows = execute_query(
            f"SELECT DISTINCT codigo_deposito FROM mart_estoque.fato_estoque "
            f"WHERE codigo_item IN {_in(itens)} AND (quantidade_estoque > 0 OR quantidade_saida_90d > 0)",
            tuple(itens),
        )
        scope_deps = sorted(r["codigo_deposito"] for r in rows)
        if not scope_deps:
            return f"# 📦 Estoque\n\nNenhum depósito com inventário ativo para: {', '.join(itens)}."

    # ── resumo por depósito (inventário ativo; ignora filtro_item) ─────────
    farol_counts = "\n".join(
        f"  SUM(CASE WHEN farol_cobertura='{f}' THEN 1 ELSE 0 END) AS n_{i},\n"
        f"  SUM(CASE WHEN custo_xml_confiavel='sim' AND farol_cobertura='{f}' "
        f"THEN valor_estoque_a_custo_xml ELSE 0 END) AS cap_{i},"
        for i, f in enumerate(_FAROIS)
    )
    sum_sql = f"""
        SELECT codigo_deposito, nome_deposito, COUNT(*) AS itens_ativos,
{farol_counts}
          SUM(CASE WHEN dias_em_ruptura > 0 THEN 1 ELSE 0 END) AS em_ruptura
        FROM mart_estoque.fato_estoque
        WHERE codigo_deposito IN {_in(scope_deps)} AND (quantidade_estoque > 0 OR quantidade_saida_90d > 0)
        GROUP BY codigo_deposito, nome_deposito
        ORDER BY codigo_deposito;
    """
    resumo_by_dep = {r["codigo_deposito"]: r for r in execute_query(sum_sql, tuple(scope_deps))}

    # ── detalhe dos itens ─────────────────────────────────────────────────
    det_where = [f"codigo_deposito IN {_in(scope_deps)}"]
    det_params: List[Any] = list(scope_deps)
    if itens:
        det_where.append(f"codigo_item IN {_in(itens)}")
        det_params += itens
    else:
        det_where.append("(quantidade_estoque > 0 OR quantidade_saida_90d > 0)")
    if filtro_curva_abc:
        cv = filtro_curva_abc.lower()
        if cv == "sem_curva":
            det_where.append("curva_abc = 'sem classificacao'")
        else:
            det_where.append("curva_abc = ?")
            det_params.append(cv)
    det_sql = f"""
        SELECT TOP {top_n}
            codigo_deposito, nome_deposito,
            codigo_item, nome_item, curva_abc, nome_fabricante, unidade_medida, lead_time_dias,
            quantidade_estoque, quantidade_comprometida, disponivel,
            quantidade_pedido_venda_aberto, quantidade_pedida,
            ROUND(quantidade_saida_30d / 30.0, 1) AS giro_dia_30d,
            ROUND(quantidade_saida_60d / 60.0, 1) AS giro_dia_60d,
            ROUND(quantidade_saida_90d / 90.0, 1) AS giro_dia_90d,
            saldo_vs_ressuprimento, cobertura_dias_90d, farol_cobertura, dias_em_ruptura,
            valor_estoque_a_custo_xml, custo_xml_confiavel
        FROM mart_estoque.fato_estoque
        WHERE {' AND '.join(det_where)}
        ORDER BY codigo_deposito, quantidade_saida_90d DESC, codigo_item;
    """
    det_rows = execute_query(det_sql, tuple(det_params))
    det_by_dep: Dict[str, List[Dict[str, Any]]] = {}
    for r in det_rows:
        det_by_dep.setdefault(r["codigo_deposito"], []).append(r)

    # ── monta o Markdown ──────────────────────────────────────────────────
    out: List[str] = [
        "# 📦 Estoque por depósito\n"
        "*Cobertura, giro e farol = base **90 dias** (inclui hoje).*\n\n" + _LEGENDA
    ]
    for dep in sorted(scope_deps):
        s = resumo_by_dep.get(dep)
        rows = det_by_dep.get(dep, [])
        nome_dep = (s or (rows[0] if rows else {})).get("nome_deposito", dep)
        out.append(f"## Depósito {dep} — {nome_dep}")
        out.append(_bloco_resumo(s))
        if rows:
            out.append(_tabela_posicao(rows))
            out.append(_tabela_giro(rows))
            out.append(_bloco_analise(rows, s))
        else:
            out.append("_Nenhum item correspondente neste depósito._")

    # Oferta de PDF: só no retorno normal e onde o export está configurado (não aparece no dev).
    if incluir_oferta_pdf and os.getenv("EXPORT_SHAREPOINT_FOLDER_URL"):
        out.append('> 📄 *Quer este relatório em PDF para baixar/compartilhar? Peça "exporta em PDF".*')

    return "\n\n".join(out)


@mcp.tool()
def estoque(
    filtro_deposito: str = "",
    filtro_item: str = "",
    filtro_curva_abc: str = "",
    top: int = 50,
    exportar_pdf: bool = False,
) -> str:
    """Relatório de estoque (Markdown) por depósito, a partir de mart_estoque.fato_estoque.

    Granularidade SEMPRE item × depósito individual (nunca soma depósitos — cada um tem giro
    próprio). Por depósito: um RESUMO (itens ativos, em ruptura, capital e distribuição por farol)
    + o DETALHE dos itens em 2 tabelas (posição & demanda / giro & saúde) + uma ANÁLISE por regras
    (onde está o capital, repor agora, excesso/transferir, tendência 30×90d). Cobertura, giro e
    farol = base 90 dias.

    Args:
        filtro_deposito: código(s) de depósito, separados por vírgula (ex.: '07-AL' ou '07-AL,07-CG').
            Match exato — '07' é a megaloja DCS, NÃO a rede '07-*'.
        filtro_item: código(s) de item, separados por vírgula (ex.: 'DW00057' ou 'DW00057,DW00010').
            Match exato.
        filtro_curva_abc: 'A'|'B'|'C'|'sem_curva' p/ filtrar os itens do detalhe ('' = todas).
        top: máximo de itens no detalhe (padrão 50, máx 1000).
        exportar_pdf: se True, gera ESTE relatório em PDF e devolve o caminho
            local (em vez do Markdown). Use quando o usuário pedir o relatório "em PDF" /
            "para baixar" / "para imprimir": re-chame esta tool com os MESMOS filtros +
            exportar_pdf=True e mostre o caminho retornado.

    **Exige ao menos `filtro_deposito` OU `filtro_item`.** Casos:
      - só depósito → resumo + TODOS os itens ativos do depósito (capado por `top`).
      - só item → para cada depósito onde o item é ativo, o resumo do depósito + a linha do item.
      - ambos → resumo do depósito + detalhe do(s) item(ns).
    Resumo = sempre o depósito inteiro (inventário ativo: estoque>0 ou venda em 90d). Os itens
    pedidos aparecem mesmo zerados (p/ enxergar ruptura). Para agregações cross-depósito ou a série
    diária, use `executar_select`.
    """
    md = montar_relatorio_md(
        filtro_deposito, filtro_item, filtro_curva_abc, top,
        incluir_oferta_pdf=not exportar_pdf,
    )
    if not exportar_pdf:
        return md
    if "Nenhum depósito com inventário ativo" in md:
        return md  # relatório vazio — não gera PDF

    # O PDF só precisa das dependências de renderização quando for solicitado.
    try:
        from export.core import exportar_markdown_pdf, nome_arquivo_seguro
        from export.relatorios import ESTOQUE_CSS, ESTOQUE_SUBSTITUICOES
    except ImportError:
        return "Exportação em PDF não está disponível neste servidor MCP."

    base = "estoque_" + (filtro_deposito or filtro_item or "geral")
    nome = nome_arquivo_seguro(base, "estoque", "pdf")
    res = exportar_markdown_pdf(
        md, "Estoque por depósito", nome,
        css_extra=ESTOQUE_CSS, substituicoes=ESTOQUE_SUBSTITUICOES,
    )
    return f"📄 Relatório de estoque em PDF: {res['url']}"


def _bloco_resumo(s: Dict[str, Any]) -> str:
    if not s:
        return "**Resumo:** sem inventário ativo neste depósito."
    n = {f: _n(s.get(f"n_{i}")) for i, f in enumerate(_FAROIS)}
    cap = {f: _n(s.get(f"cap_{i}")) for i, f in enumerate(_FAROIS)}
    itens = _n(s.get("itens_ativos"))
    cap_total = sum(cap.values())
    linhas = [f"**Resumo do depósito** — {_fmt(itens)} itens ativos · "
              f"{_fmt(s.get('em_ruptura'))} em ruptura · capital **R$ {_fmt(cap_total, 2)}** *(só preço confiável)*",
              "",
              "| Farol | Itens | % itens | Capital R$ | % capital |",
              "|---|--:|--:|--:|--:|"]
    for f in _FAROIS:
        pct_i = f"{n[f] / itens * 100:.0f}%" if itens else "—"
        pct_c = f"{cap[f] / cap_total * 100:.0f}%" if cap_total else "—"
        linhas.append(f"| {_ROTULO_RESUMO[f]} | {_fmt(n[f])} | {pct_i} | {_fmt(cap[f], 2)} | {pct_c} |")
    repor = n["critico"] + n["ponto de pedir"]
    travado_i = n["sobre-estoque"] + n["sem giro"]
    travado_c = cap["sobre-estoque"] + cap["sem giro"]
    pct_saud = f"{n['controlado'] / itens * 100:.0f}%" if itens else "—"
    linhas.append("")
    linhas.append(f"> 🟥 **Repor:** {_fmt(repor)} itens (crítico + ponto de pedir) · "
                  f"🟦 **Saudável:** {_fmt(n['controlado'])} ({pct_saud}) · "
                  f"🟫 **Capital travado** (sobre-estoque + parado): {_fmt(travado_i)} itens = "
                  f"**R$ {_fmt(travado_c, 2)}**")
    return "\n".join(linhas)


def _tabela_posicao(rows: List[Dict[str, Any]]) -> str:
    h = ["### Posição & demanda", "",
         "| Item | Curva | Fabric. | Un. | On hand | Comp. | Disp. | Ped. venda | Ped. compra | Valor R$ |",
         "|---|:--:|---|---|--:|--:|--:|--:|--:|--:|"]
    for r in rows:
        h.append(
            f"| {_item_cell(r)} | {r['curva_abc']} | {r['nome_fabricante']} | {r['unidade_medida']} | "
            f"{_fmt(r['quantidade_estoque'])} | {_fmt(r['quantidade_comprometida'])} | {_fmt(r['disponivel'])} | "
            f"{_fmt(r['quantidade_pedido_venda_aberto'])} | {_fmt(r['quantidade_pedida'])} | {_valor(r)} |"
        )
    return "\n".join(h)


def _tabela_giro(rows: List[Dict[str, Any]]) -> str:
    h = ["### Giro & saúde (base 90d)", "",
         "| Item | Lead | Giro/dia 30 | 60 | 90 | E-R | Cobertura | Farol | Ruptura |",
         "|---|--:|--:|--:|--:|--:|--:|---|--:|"]
    for r in rows:
        farol = r["farol_cobertura"]
        h.append(
            f"| {_item_cell(r)} | {_fmt(r['lead_time_dias'])}d | "
            f"{_fmt(r['giro_dia_30d'], 1)} | {_fmt(r['giro_dia_60d'], 1)} | {_fmt(r['giro_dia_90d'], 1)} | "
            f"{_er(r['saldo_vs_ressuprimento'])} | {_fmt(r['cobertura_dias_90d'], 1)} d | "
            f"{_EMOJI.get(farol, '')} {farol} | {_fmt(r['dias_em_ruptura'])} |"
        )
    return "\n".join(h)


def _bloco_analise(rows: List[Dict[str, Any]], s: Dict[str, Any]) -> str:
    parts = ["### ⚠️ Análise (regras automáticas)"]

    # 1. Onde está o capital (deposit-wide, do resumo)
    if s:
        cap = {f: _n(s.get(f"cap_{i}")) for i, f in enumerate(_FAROIS)}
        total = sum(cap.values())
        travado = cap["sobre-estoque"] + cap["sem giro"]
        if total > 0:
            pct = travado / total * 100
            t = (f"**1. Onde está o capital.** Travado **R$ {_fmt(travado, 2)} ({pct:.0f}%)** = "
                 f"sobre-estoque R$ {_fmt(cap['sobre-estoque'], 2)} + parado R$ {_fmt(cap['sem giro'], 2)}. "
                 f"Saudável R$ {_fmt(cap['controlado'], 2)} ({cap['controlado'] / total * 100:.0f}%).")
            if pct > 50:
                t += " → Alavanca: **reduzir excesso**."
            parts.append(t)
        else:
            parts.append("**1. Onde está o capital.** Sem capital com preço confiável para avaliar.")

    # 2. Repor agora — item dispara por qualquer condição de risco
    flagged = []
    for r in rows:
        disp, er = _n(r["disponivel"]), _n(r["saldo_vs_ressuprimento"])
        cob, lead = _n(r["cobertura_dias_90d"]), _n(r["lead_time_dias"])
        farol, pv, pc = r["farol_cobertura"], _n(r["quantidade_pedido_venda_aberto"]), _n(r["quantidade_pedida"])
        motivos, sev = [], 0
        if disp < 0:
            motivos.append(f"disponível {_fmt(disp)}"); sev = max(sev, 4)
        if farol == "critico":
            motivos.append("farol critico"); sev = max(sev, 4)
        if cob < lead:
            motivos.append(f"cobertura {_fmt(cob, 1)}d < lead {_fmt(lead)}d"); sev = max(sev, 3)
        if er < 0:
            motivos.append(f"E-R {_er(er)}"); sev = max(sev, 2)
        if farol == "ponto de pedir":
            motivos.append("farol ponto de pedir"); sev = max(sev, 2)
        if disp >= 0 and pv > disp and pv > 0:  # demanda comprometida supera o disponível (positivo)
            motivos.append(f"pedido de venda {_fmt(pv)} > disponível {_fmt(disp)}"); sev = max(sev, 1)
        if motivos:
            extra = f" *(pedido de compra {_fmt(pc)} em trânsito)*" if pc > 0 else ""
            flagged.append((sev, f"- {_item_cell(r)} — {'; '.join(motivos)}.{extra}"))
    cab = "**2. Repor agora** *(disponível<0 · E-R<0 · cobertura<lead · farol crítico/pedir · pedido de venda > disponível):*"
    if flagged:
        flagged.sort(key=lambda x: x[0], reverse=True)
        corpo = "\n".join(b for _, b in flagged[:_TOP_ANALISE])
    else:
        corpo = "- Nada a sinalizar nos itens mostrados."
    parts.append(cab + "\n" + corpo)

    # 3. Excesso / segurar / transferir
    excesso = sorted([r for r in rows if r["farol_cobertura"] == "sobre-estoque"],
                     key=lambda r: _n(r["saldo_vs_ressuprimento"]), reverse=True)
    linhas3 = [
        f"- {_item_cell(r)} — cobertura {_fmt(r['cobertura_dias_90d'], 1)}d, "
        f"E-R {_er(r['saldo_vs_ressuprimento'])} → segurar compra / avaliar transferência."
        for r in excesso[:_TOP_ANALISE]
    ]
    if s and _n(s.get("n_4")) > 0:  # índice 4 = 'sem giro'
        linhas3.append(f"- Dead stock do depósito: **{_fmt(s.get('n_4'))} itens sem giro = "
                       f"R$ {_fmt(s.get('cap_4'), 2)}** parados.")
    if not linhas3:
        linhas3.append("- Sem excesso relevante nos itens mostrados.")
    parts.append("**3. Excesso / segurar / transferir** *(farol sobre-estoque):*\n" + "\n".join(linhas3))

    # 4. Tendência 30 vs 90d
    tend = []
    for r in rows:
        g30, g90 = _n(r["giro_dia_30d"]), _n(r["giro_dia_90d"])
        if g90 < _PISO_GIRO:
            continue
        if g30 > 1.15 * g90:
            tend.append(f"- {_item_cell(r)} acelerando: giro/dia 30d {_fmt(g30, 1)} vs 90d {_fmt(g90, 1)} → vigiar ruptura.")
        elif g30 < 0.85 * g90:
            tend.append(f"- {_item_cell(r)} desacelerando: 30d {_fmt(g30, 1)} vs 90d {_fmt(g90, 1)} → risco de acúmulo.")
    if not tend:
        tend = ["- Demanda estável nos itens mostrados."]
    parts.append("**4. Tendência de demanda (30 vs 90d)** *(±15%):*\n" + "\n".join(tend[:_TOP_ANALISE]))

    return "\n\n".join(parts)
