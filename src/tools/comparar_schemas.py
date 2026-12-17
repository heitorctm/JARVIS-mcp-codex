#!/usr/bin/env python3
"""Tool DEV (engenharia de dados): compara a estrutura de 2 tabelas.

Sempre registrada na versão local completa.
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query
from core.sql_utils import _resolve_table


@mcp.tool()
async def comparar_schemas(tabela_a: str, tabela_b: str) -> Dict[str, Any]:
    """Compara estrutura de 2 tabelas: colunas em comum, só em A, só em B.

    Útil antes de UNION ALL pra garantir que os schemas batem. Compara nome
    da coluna E tipo de dado.

    Args:
        tabela_a: 'schema.tabela' ou só 'tabela' (resolve schema; pede desambiguação se 2+)
        tabela_b: 'schema.tabela' ou só 'tabela' (resolve schema; pede desambiguação se 2+)
    """
    sa, ta = _resolve_table(tabela_a)
    sb, tb = _resolve_table(tabela_b)

    cols_query = """
    SELECT COLUMN_NAME AS coluna, DATA_TYPE AS tipo, IS_NULLABLE AS nullable
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
    ORDER BY ORDINAL_POSITION;
    """
    cols_a = {r["coluna"]: r for r in execute_query(cols_query, (sa, ta))}
    cols_b = {r["coluna"]: r for r in execute_query(cols_query, (sb, tb))}

    if not cols_a:
        raise ValueError(f"Tabela '{tabela_a}' não encontrada.")
    if not cols_b:
        raise ValueError(f"Tabela '{tabela_b}' não encontrada.")

    set_a = set(cols_a.keys())
    set_b = set(cols_b.keys())
    comuns = sorted(set_a & set_b)
    so_a = sorted(set_a - set_b)
    so_b = sorted(set_b - set_a)

    tipos_divergentes: List[Dict[str, Any]] = []
    for c in comuns:
        if cols_a[c]["tipo"] != cols_b[c]["tipo"]:
            tipos_divergentes.append({
                "coluna": c,
                "tipo_a": cols_a[c]["tipo"],
                "tipo_b": cols_b[c]["tipo"],
            })

    return {
        "tabela_a": tabela_a,
        "tabela_b": tabela_b,
        "total_a": len(cols_a),
        "total_b": len(cols_b),
        "colunas_comuns": len(comuns),
        "so_em_a": so_a,
        "so_em_b": so_b,
        "tipos_divergentes": tipos_divergentes,
        "compativel_para_union": (not so_a) and (not so_b) and (not tipos_divergentes),
    }
