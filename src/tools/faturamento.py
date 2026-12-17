#!/usr/bin/env python3
"""Tool de faturamento — relatório agregado sobre mart_vendas.fato_vendas.

Assinatura e docstring byte-idênticas ao monólito (schema do conector).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


_DIMENSOES_FATURAMENTO = {
    "vendedor": {
        "join": "LEFT JOIN mart_comum.dim_funcionario df ON df.codigo_funcionario = fv.codigo_funcionario",
        "select": "df.nome_funcionario AS vendedor",
        "group": "df.nome_funcionario",
    },
    "loja": {
        "join": "LEFT JOIN mart_comum.dim_loja dl ON dl.codigo_loja = fv.codigo_loja",
        "select": "dl.nome_loja AS loja",
        "group": "dl.nome_loja",
    },
    "cliente": {
        "join": "LEFT JOIN mart_comum.dim_parceiro dp ON dp.codigo_parceiro = fv.codigo_parceiro",
        "select": "dp.nome_parceiro AS cliente",
        "group": "dp.nome_parceiro",
    },
    "item": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        "select": "di.nome_item AS item, di.nome_familia AS familia",
        "group": "di.nome_item, di.nome_familia",
    },
    "familia": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        "select": "di.nome_familia AS familia",
        "group": "di.nome_familia",
    },
    "kit_carga": {
        "join": "",
        "select": "fv.kit_carga",
        "group": "fv.kit_carga",
    },
}


@mcp.tool()
def faturamento(
    agrupar_por: str = "loja",
    data_inicio: str = "",
    data_fim: str = "",
    kit_carga: str = "",
    incluir_meta: bool = False,
    top: int = 50,
) -> Dict[str, Any]:
    """Retorna faturamento agregado da mart_vendas.fato_vendas.

    Consome a fato canônica do DW (já com filtros do BI aplicados:
    cancelado, parceiro_aparecer_bi, intercompany com exceção da filial 9,
    uso fiscal de venda).

    Métrica: `total_linha` (NF pura, sem frete — frete saiu da fato).

    Args:
        agrupar_por: 'vendedor', 'loja', 'cliente', 'item', 'familia' ou 'kit_carga' (padrão 'loja')
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        kit_carga:   'varejo', 'atacado' ou 'não classificado' (opcional; '' = todos)
        incluir_meta: se True e agrupar_por='vendedor', traz meta_total
        top: máximo de linhas retornadas (padrão 50)
    """
    if agrupar_por not in _DIMENSOES_FATURAMENTO:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_FATURAMENTO.keys())}"
        )
    cfg = _DIMENSOES_FATURAMENTO[agrupar_por]

    where: List[str] = []
    params: List[Any] = []
    if data_inicio:
        where.append("fv.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data <= ?")
        params.append(data_fim)
    if kit_carga:
        where.append("fv.kit_carga = ?")
        params.append(kit_carga)

    where_clause = " AND ".join(where) if where else "1=1"

    meta_select = ""
    codigo_select = ""
    group_extra = ""
    if incluir_meta and agrupar_por == "vendedor":
        # Subquery escalar CORRELACIONADA por codigo_funcionario: a meta é
        # calculada uma vez por grupo, sem cruzar com as linhas de fato_vendas.
        # Evita o fan-out do LEFT JOIN anterior, que multiplicava a meta pelo
        # número de linhas de venda do vendedor (meta inflada ~Nx).
        # ISNULL → vendedor sem meta no período retorna 0 em vez de NULL.
        #
        # Como a subquery referencia fv.codigo_funcionario fora de agregação,
        # esse código precisa estar no GROUP BY. Isso também FRAGMENTA por
        # código: um mesmo nome com 2+ codigo_funcionario no SAP (ex: 'daniela
        # videira' = 245 + 298) aparece em 1 linha por código — preserva a
        # rastreabilidade por matrícula. codigo_funcionario é exposto no SELECT
        # pra deixar claro qual código é qual.
        meta_where = ["fm.codigo_funcionario = fv.codigo_funcionario"]
        meta_params: List[Any] = []
        if data_inicio:
            meta_where.append("fm.data >= ?")
            meta_params.append(data_inicio)
        if data_fim:
            meta_where.append("fm.data <= ?")
            meta_params.append(data_fim)
        codigo_select = "fv.codigo_funcionario AS codigo_funcionario,"
        meta_select = (
            ", ISNULL((SELECT SUM(fm.meta_diaria) FROM mart_vendas.fato_metas fm"
            f" WHERE {' AND '.join(meta_where)}), 0) AS meta_total"
        )
        group_extra = ", fv.codigo_funcionario"
        # A subquery escalar aparece no SELECT, ANTES do WHERE externo —
        # seus parâmetros precisam vir na frente da lista.
        params = meta_params + params

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']},
        {codigo_select}
        COUNT(DISTINCT CONCAT(fv.tipo_documento, '|', fv.doc_entry)) AS qtd_documentos,
        SUM(fv.total_linha) AS faturamento
        {meta_select}
    FROM mart_vendas.fato_vendas fv
    {cfg['join']}
    WHERE {where_clause}
    GROUP BY {cfg['group']}{group_extra}
    ORDER BY SUM(fv.total_linha) DESC;
    """

    rows = execute_query(query, tuple(params))

    total_geral = sum(float(r.get("faturamento") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "kit_carga": kit_carga or "todos",
            "total_faturamento": round(total_geral, 2),
        },
        "query_executada": query,
    }
