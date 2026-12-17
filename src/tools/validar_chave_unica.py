#!/usr/bin/env python3
"""Tool DEV (engenharia de dados): valida unicidade de chave em uma tabela.

Sempre registrada na versão local completa.
"""
import re
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query
from core.sql_utils import _resolve_table


@mcp.tool()
async def validar_chave_unica(tabela: str, colunas: List[str]) -> Dict[str, Any]:
    """Verifica se uma coluna (ou combinação de colunas) é única na tabela.

    Útil pra validar PK de fato/dim antes de criar o modelo dbt.

    Args:
        tabela: 'schema.tabela' ou só 'tabela' (resolve schema; pede desambiguação se 2+)
        colunas: lista de colunas que compõem a chave (1 ou mais)

    Retorna:
        - eh_unica: bool
        - total_linhas, total_chaves_distintas
        - duplicatas: até 10 exemplos com a contagem
    """
    schema, table_name = _resolve_table(tabela)
    if not colunas:
        raise ValueError("Informe ao menos uma coluna.")
    for c in colunas:
        if not re.match(r"^[\w@\$]+$", c):
            raise ValueError(f"Coluna '{c}' com caractere inválido.")

    cols_sql = ", ".join(f"[{c}]" for c in colunas)

    # CONCAT_WS exige 3+ args (separador + 2 valores). Pra 1 coluna usamos direto;
    # pra múltiplas usamos CONCAT_WS com cast de cada coluna pra texto (evita
    # erro em colunas numéricas/data).
    if len(colunas) == 1:
        key_expr = f"[{colunas[0]}]"
    else:
        casts = ", ".join(f"CAST([{c}] AS NVARCHAR(MAX))" for c in colunas)
        key_expr = f"CONCAT_WS('|', {casts})"

    contagem = execute_query(
        f"""SELECT
                COUNT(*) AS total_linhas,
                COUNT(DISTINCT {key_expr}) AS chaves_distintas
            FROM [{schema}].[{table_name}]"""
    )
    total = int(contagem[0]["total_linhas"] or 0)
    distintas = int(contagem[0]["chaves_distintas"] or 0)
    eh_unica = total == distintas

    duplicatas: List[Dict[str, Any]] = []
    if not eh_unica:
        duplicatas = execute_query(
            f"""SELECT TOP 10 {cols_sql}, COUNT(*) AS ocorrencias
                FROM [{schema}].[{table_name}]
                GROUP BY {cols_sql}
                HAVING COUNT(*) > 1
                ORDER BY COUNT(*) DESC"""
        )

    return {
        "tabela": tabela,
        "colunas": colunas,
        "eh_unica": eh_unica,
        "total_linhas": total,
        "chaves_distintas": distintas,
        "duplicatas_exemplos": duplicatas,
    }
