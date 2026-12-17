#!/usr/bin/env python3
"""Tool minhas_vendas — vendas de UM vendedor sobre mart_vendas.fato_vendas.

Variante "self-service" da tool faturamento: o recorte por vendedor
(`codigo_funcionario`) é INEGOCIÁVEL — toda query sai com
`WHERE fv.codigo_funcionario = ?`. O código vem da tool identificar_vendedor
(nunca adivinhar a partir do nome: há homônimos na base).
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query


_AGRUPAMENTOS = {
    "mes": {
        "select": "CONVERT(char(7), fv.data, 120) AS mes,",
        "join": "",
        "group": "CONVERT(char(7), fv.data, 120)",
        "order": "CONVERT(char(7), fv.data, 120) DESC",
    },
    "total": {
        "select": "",
        "join": "",
        "group": "",
        "order": "",
    },
    "cliente": {
        "select": "dp.nome_parceiro AS cliente,",
        "join": "LEFT JOIN mart_comum.dim_parceiro dp ON dp.codigo_parceiro = fv.codigo_parceiro",
        "group": "dp.nome_parceiro",
        "order": "SUM(fv.total_linha) DESC",
    },
    "item": {
        "select": "di.nome_item AS item, di.nome_familia AS familia,",
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        "group": "di.nome_item, di.nome_familia",
        "order": "SUM(fv.total_linha) DESC",
    },
}


@mcp.tool()
def minhas_vendas(
    codigo_funcionario: int,
    agrupar_por: str = "mes",
    data_inicio: str = "",
    data_fim: str = "",
    incluir_meta: bool = False,
    top: int = 50,
) -> Dict[str, Any]:
    """Faturamento de UM vendedor, agregado, sobre mart_vendas.fato_vendas.

    Consome a fato canônica do DW (já com filtros do BI aplicados: cancelado,
    parceiro_aparecer_bi, intercompany com exceção da filial 9, uso fiscal de
    venda). Métrica: SUM(total_linha) — o sinal JÁ VEM LÍQUIDO na fato
    (NF +1, estorno/devolução −1): NÃO reaplique CASE de devolução nem
    filtre estornos, senão o número dobra o desconto ou perde o abatimento.

    FLUXO OBRIGATÓRIO: obtenha o `codigo_funcionario` com a tool
    identificar_vendedor ANTES de chamar esta (o nome não é chave — há
    homônimos). Esta tool NÃO aceita nome.

    Agrupamentos (`agrupar_por`):
    - 'mes' (padrão): 1 linha por mês (formato 'YYYY-MM'), do mais recente
      ao mais antigo.
    - 'total': 1 linha única com o consolidado do período.
    - 'cliente': por cliente (nome via dim_parceiro), maiores primeiro.
    - 'item': por item + família (via dim_item), maiores primeiro.

    Colunas retornadas: a dimensão do agrupamento + `qtd_documentos`
    (documentos distintos: NFs e devoluções) + `faturamento` (R$ líquido).
    Com `incluir_meta=True`, ganha também a coluna `meta` (R$ de meta do
    PRÓPRIO vendedor, de mart_vendas.fato_metas, no mesmo recorte).

    Meta do próprio vendedor (`incluir_meta=True`):
    - Só funciona com agrupar_por='mes' ou 'total' — a meta é definida por
      vendedor×dia e NÃO se decompõe por cliente/item (ValueError nos demais).
    - 'mes': a meta do mês casa com o faturamento do mês; 'total': meta
      somada do período inteiro.
    - O resumo ganha `total_meta`, `atingimento_pct` (None quando a meta é 0)
      e a nota `meta_zero_significa`.
    - ⚠️ meta 0 NÃO significa necessariamente "sem meta": pode ser férias,
      afastamento ou vendedor sem cadastro na planilha de metas. Diga isso
      ao usuário quando aparecer; só calcule atingimento com meta > 0.

    Args:
        codigo_funcionario: código do vendedor (SlpCode) — OBRIGATÓRIO, > 0.
            Venha da tool identificar_vendedor.
        agrupar_por: 'mes' (padrão), 'total', 'cliente' ou 'item'.
        data_inicio: YYYY-MM-DD (opcional; '' = sem início).
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim).
        incluir_meta: se True, traz a meta do próprio vendedor (fato_metas)
            junto do realizado. Só com agrupar_por='mes' ou 'total'.
        top: máximo de linhas retornadas (padrão 50, máx 1000).
    """
    try:
        codigo = int(codigo_funcionario)
    except (TypeError, ValueError):
        codigo = 0
    if codigo <= 0:
        raise ValueError(
            "codigo_funcionario é obrigatório e deve ser > 0. Use a tool "
            "identificar_vendedor para resolver o nome do vendedor no código "
            "antes de chamar minhas_vendas."
        )
    if agrupar_por not in _AGRUPAMENTOS:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_AGRUPAMENTOS.keys())}"
        )
    if incluir_meta and agrupar_por not in ("mes", "total"):
        raise ValueError(
            "incluir_meta só funciona com agrupar_por='mes' ou 'total' "
            "(a meta não se decompõe por cliente/item)."
        )
    cfg = _AGRUPAMENTOS[agrupar_por]

    # WHERE por vendedor é inegociável — primeiro predicado, sempre.
    where: List[str] = ["fv.codigo_funcionario = ?"]
    params: List[Any] = [codigo]
    if data_inicio:
        where.append("fv.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where)

    meta_select = ""
    if incluir_meta:
        # Subquery escalar CORRELACIONADA (molde da tool faturamento): a meta
        # vem de mart_vendas.fato_metas SEM cruzar com as linhas da
        # fato_vendas — um JOIN multiplicaria a meta pelo número de linhas
        # de venda do vendedor (meta inflada ~Nx).
        # ISNULL → período sem meta retorna 0 em vez de NULL (mas meta 0
        # também pode ser férias/afastamento/sem cadastro — ver docstring).
        meta_where = ["fm.codigo_funcionario = ?"]
        meta_params: List[Any] = [codigo]
        if data_inicio:
            meta_where.append("fm.data >= ?")
            meta_params.append(data_inicio)
        if data_fim:
            meta_where.append("fm.data <= ?")
            meta_params.append(data_fim)
        if agrupar_por == "mes":
            # Casa a meta do mês com o faturamento do mês. A expressão de mês
            # do lado fv está no GROUP BY, então pode ser referenciada aqui.
            meta_where.append(
                "CONVERT(char(7), fm.data, 120) = CONVERT(char(7), fv.data, 120)"
            )
        meta_select = (
            ", ISNULL((SELECT SUM(fm.meta_diaria) FROM mart_vendas.fato_metas fm"
            f" WHERE {' AND '.join(meta_where)}), 0) AS meta"
        )
        # A subquery escalar aparece no SELECT, ANTES do WHERE externo —
        # seus parâmetros precisam vir na frente da lista.
        params = meta_params + params

    group_clause = f"GROUP BY {cfg['group']}" if cfg["group"] else ""
    order_clause = f"ORDER BY {cfg['order']}" if cfg["order"] else ""

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']}
        COUNT(DISTINCT CONCAT(fv.tipo_documento, '|', fv.doc_entry)) AS qtd_documentos,
        SUM(fv.total_linha) AS faturamento
        {meta_select}
    FROM mart_vendas.fato_vendas fv
    {cfg['join']}
    WHERE {where_clause}
    {group_clause}
    {order_clause};
    """
    rows = execute_query(query, tuple(params))

    total_faturamento = sum(float(r.get("faturamento") or 0) for r in rows)
    resumo: Dict[str, Any] = {
        "codigo_funcionario": codigo,
        "agrupar_por": agrupar_por,
        "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
        "total_faturamento": round(total_faturamento, 2),
    }
    if incluir_meta:
        total_meta = sum(float(r.get("meta") or 0) for r in rows)
        resumo["total_meta"] = round(total_meta, 2)
        resumo["atingimento_pct"] = (
            round(100 * total_faturamento / total_meta, 1) if total_meta else None
        )
        resumo["meta_zero_significa"] = (
            "meta 0 pode ser férias/afastamento/sem cadastro — não é "
            "necessariamente 'sem meta'"
        )
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": resumo,
        "query_executada": query,
    }
