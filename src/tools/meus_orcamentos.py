#!/usr/bin/env python3
"""Tool meus_orcamentos — orçamentos de UM vendedor sobre mart_vendas.fato_orcamentos.

Topo do funil comercial (OQUT/QUT1): intenção, ainda não é venda. O recorte por
vendedor (`codigo_funcionario`) é INEGOCIÁVEL — toda query sai com
`WHERE fo.codigo_funcionario = ?`. Código via tool identificar_vendedor.

Colunas reais da fato usadas aqui (schema.yml do dbt): data (CreateDate),
doc_entry, total_linha (sem sinal, +1), status_documento ('aberto'/'fechado' —
DocStatus, NÃO indica conversão em venda), cancelado ('nao'/'cancelado'/
'estorno' — atributo, não filtro), margem_contribuicao_valor.
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query

_STATUS_VALIDOS = ("", "aberto", "fechado")


@mcp.tool()
def meus_orcamentos(
    codigo_funcionario: int,
    status: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Orçamentos de UM vendedor, agregados por mês, sobre mart_vendas.fato_orcamentos.

    Orçamento é INTENÇÃO (topo do funil) — não é venda nem pedido. NÃO some
    `valor_orcado` com faturamento (minhas_vendas) ou com pedido
    (meus_pedidos): orçado ≠ pedido ≠ vendido são medidas distintas.

    FLUXO OBRIGATÓRIO: obtenha o `codigo_funcionario` com a tool
    identificar_vendedor ANTES de chamar esta (nome não é chave — há
    homônimos). Esta tool NÃO aceita nome.

    Semântica dos campos:
    - `status_documento` = 'aberto'/'fechado' (DocStatus do SAP). ⚠️ 'fechado'
      NÃO significa "virou venda" — é só o status do documento.
    - `cancelado` é atributo, não filtro: os cancelados ENTRAM na contagem
      (a coluna `qtd_cancelados` mostra quantos são). Para pipeline ativo,
      leia `qtd_orcamentos − qtd_cancelados` ou avise o usuário.
    - ⚠️ Outliers: o orçamento não tem validação de entrada no SAP — existem
      linhas absurdas (preço de R$ 373 mi). Se `valor_orcado` de um mês
      parecer impossível, desconfie de outlier de digitação, não de venda.

    Colunas retornadas por mês ('YYYY-MM', mais recente primeiro):
    `qtd_orcamentos` (documentos distintos), `qtd_abertos`, `qtd_cancelados`,
    `valor_orcado` (R$ = SUM(total_linha), sem sinal),
    `margem_contribuicao` (R$ = SUM(margem_contribuicao_valor), custo lista
    178 com placeholder — margem inflada em item sem custo real é esperada).

    Args:
        codigo_funcionario: código do vendedor (SlpCode) — OBRIGATÓRIO, > 0.
            Venha da tool identificar_vendedor.
        status: '' = todos (padrão), 'aberto' ou 'fechado' (status_documento).
        data_inicio: YYYY-MM-DD (opcional; '' = sem início).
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
            "antes de chamar meus_orcamentos."
        )
    if status not in _STATUS_VALIDOS:
        raise ValueError(
            "status deve ser '' (todos), 'aberto' ou 'fechado'"
        )

    # WHERE por vendedor é inegociável — primeiro predicado, sempre.
    where: List[str] = ["fo.codigo_funcionario = ?"]
    params: List[Any] = [codigo]
    if status:
        where.append("fo.status_documento = ?")
        params.append(status)
    if data_inicio:
        where.append("fo.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fo.data <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where)

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        CONVERT(char(7), fo.data, 120) AS mes,
        COUNT(DISTINCT fo.doc_entry) AS qtd_orcamentos,
        COUNT(DISTINCT CASE WHEN fo.status_documento = 'aberto' THEN fo.doc_entry END) AS qtd_abertos,
        COUNT(DISTINCT CASE WHEN fo.cancelado <> 'nao' THEN fo.doc_entry END) AS qtd_cancelados,
        SUM(fo.total_linha) AS valor_orcado,
        SUM(fo.margem_contribuicao_valor) AS margem_contribuicao
    FROM mart_vendas.fato_orcamentos fo
    WHERE {where_clause}
    GROUP BY CONVERT(char(7), fo.data, 120)
    ORDER BY CONVERT(char(7), fo.data, 120) DESC;
    """
    rows = execute_query(query, tuple(params))

    total_orcado = sum(float(r.get("valor_orcado") or 0) for r in rows)
    total_orcamentos = sum(int(r.get("qtd_orcamentos") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "codigo_funcionario": codigo,
            "status": status or "todos",
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "total_orcamentos": total_orcamentos,
            "total_valor_orcado": round(total_orcado, 2),
        },
        "query_executada": query,
    }
