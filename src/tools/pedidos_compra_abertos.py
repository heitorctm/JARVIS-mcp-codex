#!/usr/bin/env python3
"""Tool de pedidos de compra — o que está A CAMINHO do fornecedor.

Fonte: mart_compras.fato_pedidos_compra (grão = LINHA de pedido de compra OPOR/POR1).
Complementa a visão de estoque: `fato_estoque.quantidade_pedida` é o AGREGADO da
compra em trânsito por item×depósito; aqui dá para abrir POR PEDIDO — qual
fornecedor, qual documento, quanto ainda falta chegar (`quantidade_aberto`).

Frescor: dados de D-1 (ingestão de compras 05:15 + build dbt 06:00).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


def _split_csv(s: str) -> List[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _in(values: List[str]) -> str:
    """Placeholders parametrizados p/ IN (...) — só conta '?', nenhum dado interpolado."""
    return "(" + ",".join("?" * len(values)) + ")"


# Agrupamentos agregados (o 'detalhe' é tratado à parte, linha a linha).
_DIMENSOES_PEDIDOS = {
    "item": {
        "select": "fp.codigo_item, fp.nome_item, fp.nome_familia",
        "group": "fp.codigo_item, fp.nome_item, fp.nome_familia",
    },
    "fornecedor": {
        "select": "fp.codigo_fornecedor, fp.nome_fornecedor",
        "group": "fp.codigo_fornecedor, fp.nome_fornecedor",
    },
    "deposito": {
        "select": "fp.codigo_deposito",
        "group": "fp.codigo_deposito",
    },
}

# Colunas do modo 'detalhe' (linha a linha da fato).
_COLUNAS_DETALHE = (
    "fp.doc_entry, fp.numero_documento, fp.data_emissao, fp.status_documento, "
    "fp.codigo_fornecedor, fp.nome_fornecedor, fp.numero_linha, "
    "fp.codigo_item, fp.nome_item, fp.nome_familia, fp.codigo_deposito, "
    "fp.quantidade, fp.quantidade_aberto, fp.status_linha, "
    "fp.preco_unitario, fp.total_linha"
)


@mcp.tool()
def pedidos_compra_abertos(
    agrupar_por: str = "item",
    filtro_item: str = "",
    filtro_deposito: str = "",
    filtro_fornecedor: str = "",
    incluir_fechados: bool = False,
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Pedidos de compra em aberto (o que está a caminho do fornecedor), de mart_compras.fato_pedidos_compra.

    Responde "o que já foi pedido e ainda não chegou": quantidade em aberto por
    item, fornecedor ou depósito — ou o detalhe linha a linha de cada pedido.
    Complementa `fato_estoque.quantidade_pedida` (que é só o agregado por
    item×depósito): aqui dá para ver QUAL pedido/fornecedor está pendente.

    Frescor: dados de D-1 (ingestão de compras diária às 05:15 + build às 06:00) —
    um pedido criado hoje só aparece amanhã.

    Args:
        agrupar_por: 'item' (padrão), 'fornecedor' ou 'deposito' — agregados com
            SUM(quantidade_aberto), SUM(total_linha) e nº de pedidos distintos;
            ou 'detalhe' — linha a linha do pedido (documento, fornecedor, item,
            quantidades, status, preço).
        filtro_item: código(s) de item, separados por vírgula (match exato; '' = todos).
        filtro_deposito: código(s) de depósito, separados por vírgula (match exato; '' = todos).
        filtro_fornecedor: nome do fornecedor, match parcial/LIKE ('' = todos).
        incluir_fechados: se False (padrão), só linhas com status_linha = 'aberto'
            (o que ainda vai chegar). True traz também as linhas já entregues/fechadas.
        data_inicio: YYYY-MM-DD sobre data_emissao (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD sobre data_emissao (opcional; '' = sem fim)
        top: máximo de linhas retornadas (padrão 50, máx 1000)
    """
    modos = list(_DIMENSOES_PEDIDOS.keys()) + ["detalhe"]
    if agrupar_por not in modos:
        raise ValueError(f"agrupar_por deve ser um de: {modos}")
    top_n = max(1, min(int(top), 1000))

    where: List[str] = []
    params: List[Any] = []
    if not incluir_fechados:
        where.append("fp.status_linha = 'aberto'")
    itens = _split_csv(filtro_item)
    if itens:
        where.append(f"fp.codigo_item IN {_in(itens)}")
        params += itens
    depositos = _split_csv(filtro_deposito)
    if depositos:
        where.append(f"fp.codigo_deposito IN {_in(depositos)}")
        params += depositos
    if filtro_fornecedor:
        where.append("fp.nome_fornecedor LIKE ?")
        params.append(f"%{filtro_fornecedor}%")
    if data_inicio:
        where.append("fp.data_emissao >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fp.data_emissao <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where) if where else "1=1"

    if agrupar_por == "detalhe":
        query = f"""
    SELECT TOP {top_n}
        {_COLUNAS_DETALHE}
    FROM mart_compras.fato_pedidos_compra fp
    WHERE {where_clause}
    ORDER BY fp.data_emissao DESC, fp.doc_entry DESC, fp.numero_linha;
    """
    else:
        cfg = _DIMENSOES_PEDIDOS[agrupar_por]
        query = f"""
    SELECT TOP {top_n}
        {cfg['select']},
        SUM(fp.quantidade_aberto) AS quantidade_aberto,
        SUM(fp.total_linha) AS total_linha,
        COUNT(DISTINCT fp.doc_entry) AS qtd_pedidos
    FROM mart_compras.fato_pedidos_compra fp
    WHERE {where_clause}
    GROUP BY {cfg['group']}
    ORDER BY SUM(fp.quantidade_aberto) DESC;
    """

    rows = execute_query(query, tuple(params))

    total_aberto = sum(float(r.get("quantidade_aberto") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "escopo": "todas as linhas" if incluir_fechados else "só linhas abertas",
            "periodo_emissao": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "filtro_item": filtro_item or "todos",
            "filtro_deposito": filtro_deposito or "todos",
            "filtro_fornecedor": filtro_fornecedor or "todos",
            "quantidade_aberto_total": round(total_aberto, 2),
            "frescor": "D-1 (ingestão 05:15 + build 06:00)",
        },
        "query_executada": query,
    }
