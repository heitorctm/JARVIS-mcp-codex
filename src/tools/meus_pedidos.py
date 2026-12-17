#!/usr/bin/env python3
"""Tool meus_pedidos — pedidos de venda de UM vendedor sobre mart_vendas.fato_pedidos_venda.

Etapa intermediária do funil (ORDR/RDR1): compromisso, ainda não faturado. O
recorte por vendedor (`codigo_funcionario`) é INEGOCIÁVEL — toda query sai com
`WHERE fp.codigo_funcionario = ?`. Código via tool identificar_vendedor.

Colunas reais da fato usadas aqui (schema.yml do dbt): data (CreateDate),
data_entrega_prevista, doc_entry, total_linha (sem sinal, +1), quantidade,
quantidade_aberto (saldo da linha ainda não faturado — SEMI-ADITIVA: estado,
não fluxo), id_nf_destino (NULL = linha ainda não faturada), status_documento
('aberto'/'fechado'), cancelado ('nao'/'cancelado'/'estorno' — atributo).
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query

_STATUS_VALIDOS = ("", "aberto", "fechado")


@mcp.tool()
def meus_pedidos(
    codigo_funcionario: int,
    status: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Pedidos de venda de UM vendedor, agregados por mês, sobre mart_vendas.fato_pedidos_venda.

    Pedido é COMPROMISSO ainda não faturado — não é venda nem orçamento. NÃO
    some `valor_pedido` com faturamento (minhas_vendas) ou com orçado
    (meus_orcamentos): orçado ≠ pedido ≠ vendido são medidas distintas.

    FLUXO OBRIGATÓRIO: obtenha o `codigo_funcionario` com a tool
    identificar_vendedor ANTES de chamar esta (nome não é chave — há
    homônimos). Esta tool NÃO aceita nome.

    Semântica dos campos:
    - `status_documento` = 'aberto'/'fechado' (DocStatus do SAP).
    - `cancelado` é atributo, não filtro (~23% dos pedidos são cancelados e
      ENTRAM na contagem — a coluna `qtd_cancelados` mostra quantos são).
      Para pipeline ativo, leia `qtd_pedidos − qtd_cancelados` ou avise.
    - Backlog: `quantidade_em_aberto` soma o saldo AINDA NÃO FATURADO das
      linhas (quantidade_aberto da fato). É SEMI-ADITIVA — um retrato do
      estado ATUAL, não um fluxo do mês: não compare "backlog de janeiro vs
      fevereiro" como se fosse evolução; o mês aqui é o mês de CRIAÇÃO do
      pedido que ainda carrega saldo.
    - `linhas_nao_faturadas` conta linhas com `id_nf_destino` NULL (ainda sem
      NF gerada).

    Colunas retornadas por mês ('YYYY-MM', mais recente primeiro):
    `qtd_pedidos` (documentos distintos), `qtd_abertos`, `qtd_cancelados`,
    `valor_pedido` (R$ = SUM(total_linha), sem sinal), `quantidade_em_aberto`
    (unidades não faturadas), `linhas_nao_faturadas`.

    Args:
        codigo_funcionario: código do vendedor (SlpCode) — OBRIGATÓRIO, > 0.
            Venha da tool identificar_vendedor.
        status: '' = todos (padrão), 'aberto' ou 'fechado' (status_documento).
        data_inicio: YYYY-MM-DD (opcional; '' = sem início; filtra pela data
            de CRIAÇÃO do pedido, não pela entrega).
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim).
        top: máximo de meses retornados (padrão 50, máx 1000).
    """
    try:
        codigo = int(codigo_funcionario)
    except (TypeError, ValueError):
        codigo = 0
    if codigo <= 0:
        raise ValueError(
            "codigo_funcionario é obrigatório e deve ser > 0. Use a tool "
            "identificar_vendedor para resolver o nome do vendedor no código "
            "antes de chamar meus_pedidos."
        )
    if status not in _STATUS_VALIDOS:
        raise ValueError(
            "status deve ser '' (todos), 'aberto' ou 'fechado'"
        )

    # WHERE por vendedor é inegociável — primeiro predicado, sempre.
    where: List[str] = ["fp.codigo_funcionario = ?"]
    params: List[Any] = [codigo]
    if status:
        where.append("fp.status_documento = ?")
        params.append(status)
    if data_inicio:
        where.append("fp.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fp.data <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where)

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        CONVERT(char(7), fp.data, 120) AS mes,
        COUNT(DISTINCT fp.doc_entry) AS qtd_pedidos,
        COUNT(DISTINCT CASE WHEN fp.status_documento = 'aberto' THEN fp.doc_entry END) AS qtd_abertos,
        COUNT(DISTINCT CASE WHEN fp.cancelado <> 'nao' THEN fp.doc_entry END) AS qtd_cancelados,
        SUM(fp.total_linha) AS valor_pedido,
        SUM(fp.quantidade_aberto) AS quantidade_em_aberto,
        SUM(CASE WHEN fp.id_nf_destino IS NULL THEN 1 ELSE 0 END) AS linhas_nao_faturadas
    FROM mart_vendas.fato_pedidos_venda fp
    WHERE {where_clause}
    GROUP BY CONVERT(char(7), fp.data, 120)
    ORDER BY CONVERT(char(7), fp.data, 120) DESC;
    """
    rows = execute_query(query, tuple(params))

    total_pedido = sum(float(r.get("valor_pedido") or 0) for r in rows)
    total_pedidos = sum(int(r.get("qtd_pedidos") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "codigo_funcionario": codigo,
            "status": status or "todos",
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "total_pedidos": total_pedidos,
            "total_valor_pedido": round(total_pedido, 2),
        },
        "query_executada": query,
    }
