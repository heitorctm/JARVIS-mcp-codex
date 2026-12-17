#!/usr/bin/env python3
"""Tool executar_select — SELECT ad-hoc somente leitura com teto de linhas (TOP).

Nenhuma regra de negócio. Assinatura e docstring byte-idênticas ao monólito
(o conector do Copilot Studio depende do schema exato).
"""
from typing import Dict, Any

from app import mcp
from core.db import execute_query
from core.sql_utils import injetar_top


@mcp.tool()
def executar_select(query: str, limite: int = 100) -> Dict[str, Any]:
    """Executa uma query SELECT no banco (somente leitura).

    Args:
        query: Query SELECT/WITH (SQL Server syntax — use TOP em vez de LIMIT)
        limite: máximo de linhas (padrão 100, máx 1000). Use 0 para desligar (não injetar TOP).

    Comportamento de TOP:
    - Se a query já tem TOP/OFFSET/FETCH FIRST, não mexe
    - Se a query é set-op (UNION/INTERSECT/EXCEPT), não injeta (envelopar quebraria)
    - Se a outer SELECT é agregação (COUNT/SUM/AVG/MIN/MAX direto), não injeta
    - Caso contrário, injeta TOP {limite}

    Segurança:
    - Garantida no banco: o usuário da conexão tem apenas permissão de leitura
      (db_datareader + DENY explícito de INSERT/UPDATE/DELETE/EXECUTE/ALTER).
    """
    # Normaliza limite (negativo → padrão 100; teto 1000). 0 = sem TOP (mantido).
    if limite < 0:
        limite = 100
    elif limite > 1000:
        limite = 1000

    # Injeta TOP no SELECT externo quando aplicável (lógica compartilhada em sql_utils).
    final_query, injetou = injetar_top(query, limite)

    results = execute_query(final_query)
    return {
        "dados": results,
        "total_linhas": len(results),
        "query_executada": final_query,
        "limite_aplicado": limite if injetou else "sem limite (agregação/union/explícito)",
    }
