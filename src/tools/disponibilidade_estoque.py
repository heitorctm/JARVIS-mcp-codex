#!/usr/bin/env python3
"""Tool de disponibilidade de estoque — posição enxuta item × depósito.

Recorte leve da mart_estoque.fato_estoque: só as colunas de POSIÇÃO (on hand,
comprometido, disponível, compra a caminho, pedido de venda em aberto), ordenado
com a RUPTURA primeiro (disponivel ASC). Para o relatório completo de saúde do
depósito (giro, farol, capital, análise), use a tool `estoque`.

Granularidade SEMPRE item × depósito individual — NUNCA some depósitos (cada
depósito tem operação própria; somar mascara ruptura local).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


def _split_csv(s: str) -> List[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _in(values: List[str]) -> str:
    """Placeholders parametrizados p/ IN (...) — só conta '?', nenhum dado interpolado."""
    return "(" + ",".join("?" * len(values)) + ")"


@mcp.tool()
def disponibilidade_estoque(
    filtro_item: str,
    apenas_com_disponivel: bool = False,
    top: int = 50,
) -> Dict[str, Any]:
    """Disponibilidade de estoque por item × depósito, de mart_estoque.fato_estoque.

    Responde "tem esse item? onde? quanto dá para prometer?": posição por
    item × depósito, ordenada do MENOR disponível para o maior (ruptura aparece
    primeiro). NUNCA some depósitos — cada linha é um depósito individual e o
    giro/operação é por depósito.

    Colunas retornadas: quantidade_estoque (on hand), quantidade_comprometida,
    disponivel = estoque − comprometido (PODE SER NEGATIVO — venda comprometida
    acima do físico), quantidade_pedida = compra a caminho do fornecedor (dado
    de D-1) e quantidade_pedido_venda_aberto (demanda de pedidos de venda ainda
    não entregues).

    Args:
        filtro_item: código(s) de item, separados por vírgula (match exato; ex.:
            'DW00057' ou 'DW00057,DW00010'). Obrigatório.
        apenas_com_disponivel: se True, só linhas com disponivel > 0 (útil para
            "onde consigo atender este pedido?").
        top: máximo de linhas retornadas (padrão 50, máx 1000).

    **Exige `filtro_item`** — sem recorte a resposta seria a fato inteira
    (dezenas de milhares de linhas item×depósito). Para a visão de um depósito
    inteiro, use a tool `estoque` com `filtro_deposito`.
    """
    itens = _split_csv(filtro_item)
    if not itens:
        raise ValueError(
            "Informe filtro_item (código(s) de item) — a consulta é por "
            "item × depósito e precisa de um recorte."
        )
    top_n = max(1, min(int(top), 1000))

    where: List[str] = [f"fe.codigo_item IN {_in(itens)}"]
    params: List[Any] = list(itens)
    if apenas_com_disponivel:
        where.append("fe.disponivel > 0")

    query = f"""
    SELECT TOP {top_n}
        fe.codigo_item,
        fe.nome_item,
        fe.codigo_deposito,
        fe.nome_deposito,
        fe.quantidade_estoque,
        fe.quantidade_comprometida,
        fe.disponivel,
        fe.quantidade_pedida,
        fe.quantidade_pedido_venda_aberto
    FROM mart_estoque.fato_estoque fe
    WHERE {' AND '.join(where)}
    ORDER BY fe.disponivel ASC, fe.codigo_item, fe.codigo_deposito;
    """

    rows = execute_query(query, tuple(params))

    em_ruptura = sum(1 for r in rows if float(r.get("disponivel") or 0) < 0)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "filtro_item": filtro_item,
            "apenas_com_disponivel": apenas_com_disponivel,
            "linhas_com_disponivel_negativo": em_ruptura,
            "ordenacao": "disponivel ASC (ruptura primeiro)",
            "observacao": "posição por item×depósito — nunca some depósitos; "
                          "quantidade_pedida = compra a caminho (D-1); "
                          "disponivel = estoque − comprometido (pode ser negativo)",
        },
        "query_executada": query,
    }
