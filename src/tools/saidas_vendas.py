#!/usr/bin/env python3
"""Tool de saídas por venda — DEMANDA em quantidade sobre mart_vendas.fato_vendas.

Perfil de consumo: planejamento de ESTOQUE/suprimentos, não comercial. Por decisão,
o SELECT NÃO expõe colunas de R$/margem — quem planeja reposição enxerga volume
(quantidades e nº de documentos), não resultado comercial. Para faturamento use as
tools `faturamento`/`vendas_loja`; para margem, a tool `margem`.

A quantidade vem com o SINAL da fato (NF +1, devolução/estorno −1): o SUM entrega
a demanda LÍQUIDA — devolução abate a saída.
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


def _split_csv(s: str) -> List[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _in(values: List[str]) -> str:
    """Placeholders parametrizados p/ IN (...) — só conta '?', nenhum dado interpolado."""
    return "(" + ",".join("?" * len(values)) + ")"


_DIMENSOES_SAIDAS = {
    "item": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        "select": "fv.codigo_item, di.nome_item AS item",
        "group": "fv.codigo_item, di.nome_item",
    },
    "item_loja": {
        "join": (
            "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item "
            "LEFT JOIN mart_comum.dim_loja dl ON dl.codigo_loja = fv.codigo_loja"
        ),
        "select": "fv.codigo_item, di.nome_item AS item, fv.codigo_loja, dl.nome_loja AS loja",
        "group": "fv.codigo_item, di.nome_item, fv.codigo_loja, dl.nome_loja",
    },
    "loja": {
        "join": "LEFT JOIN mart_comum.dim_loja dl ON dl.codigo_loja = fv.codigo_loja",
        "select": "fv.codigo_loja, dl.nome_loja AS loja",
        "group": "fv.codigo_loja, dl.nome_loja",
    },
    "mes": {
        "join": "",
        # CONVERT(char(7), ..., 120) = 'YYYY-MM' — compatível com SQL Server 2019.
        "select": "CONVERT(char(7), fv.data, 120) AS mes",
        "group": "CONVERT(char(7), fv.data, 120)",
    },
}


@mcp.tool()
def saidas_vendas(
    agrupar_por: str = "item",
    filtro_item: str = "",
    codigo_loja: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Saídas por venda em QUANTIDADE (demanda p/ planejamento) a partir de mart_vendas.fato_vendas.

    Uso esperado: planejamento de estoque/reposição — "quanto saiu de cada item,
    em cada loja, por mês". SÓ QUANTIDADES: por decisão, esta tool não retorna
    valores em R$ nem margem (o perfil de estoque não vê resultado comercial).

    A quantidade usa o sinal da fato (NF +1, devolução/estorno −1): o SUM já é a
    demanda LÍQUIDA — uma devolução ABATE a saída do período em que ocorreu.
    Consome a fato canônica do DW (filtros do BI já aplicados).

    Args:
        agrupar_por: 'item' (padrão), 'item_loja' (item × loja — grão típico de
            reposição), 'loja' ou 'mes' (YYYY-MM, série temporal da demanda).
        filtro_item: código(s) de item, separados por vírgula (match exato; '' = todos).
        codigo_loja: filtra uma loja (match exato; '' = todas).
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        top: máximo de linhas retornadas (padrão 50, máx 1000)
    """
    if agrupar_por not in _DIMENSOES_SAIDAS:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_SAIDAS.keys())}"
        )
    cfg = _DIMENSOES_SAIDAS[agrupar_por]

    where: List[str] = []
    params: List[Any] = []
    itens = _split_csv(filtro_item)
    if itens:
        where.append(f"fv.codigo_item IN {_in(itens)}")
        params += itens
    if codigo_loja:
        where.append("fv.codigo_loja = ?")
        params.append(codigo_loja.strip())
    if data_inicio:
        where.append("fv.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where) if where else "1=1"

    # SEM colunas de R$/margem no SELECT — decisão de perfil (estoque não vê comercial).
    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']},
        SUM(fv.quantidade) AS quantidade_saida,
        COUNT(DISTINCT CONCAT(fv.tipo_documento, '|', fv.doc_entry)) AS qtd_documentos
    FROM mart_vendas.fato_vendas fv
    {cfg['join']}
    WHERE {where_clause}
    GROUP BY {cfg['group']}
    ORDER BY {"mes ASC" if agrupar_por == "mes" else "SUM(fv.quantidade) DESC"};
    """

    rows = execute_query(query, tuple(params))

    total_quantidade = sum(float(r.get("quantidade_saida") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "filtro_item": filtro_item or "todos",
            "codigo_loja": codigo_loja or "todas",
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "quantidade_saida_total": round(total_quantidade, 2),
            "observacao": "quantidade líquida (devolução abate); sem R$ por decisão de perfil",
        },
        "query_executada": query,
    }
