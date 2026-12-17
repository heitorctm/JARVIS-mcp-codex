#!/usr/bin/env python3
"""Tool buscar_coluna — busca de coluna por nome (LIKE) em todo o catálogo.

Só toca sys.* e os helpers — nenhuma regra de negócio. Assinatura e docstring
byte-idênticas ao monólito (o conector do Copilot Studio depende do schema exato).
"""
from typing import Dict, Any

from app import mcp
from core.db import execute_query
from core.sql_utils import _validar_identificador


@mcp.tool()
def buscar_coluna(termo: str, schema: str = "") -> Dict[str, Any]:
    """Busca colunas por nome (LIKE) em todas as tabelas permitidas.

    Útil pra responder "tem alguma coluna com 'aparecer_bi' em alguma tabela?"
    sem precisar inspecionar cada tabela manualmente.

    Args:
        termo: parte do nome da coluna (sem %)
        schema: opcional, restringe a um schema (ex: 'mart_vendas'). Vazio ('') = todos.
    """
    schema_filtro = schema if schema else None
    if schema_filtro:
        _validar_identificador(schema_filtro, "Schema")

    # via sys.* (não INFORMATION_SCHEMA) pra poder trazer a description (MS_Description)
    # junto, no mesmo padrão de join por column_id do descrever_tabela.
    query = f"""
    SELECT
        s.name + '.' + o.name              AS tabela,
        c.name                             AS coluna,
        TYPE_NAME(c.user_type_id)          AS tipo,
        CASE WHEN c.is_nullable = 1 THEN 'YES' ELSE 'NO' END AS nullable,
        CAST(ep.value AS NVARCHAR(MAX))    AS description
    FROM sys.columns c
    JOIN sys.objects o ON o.object_id = c.object_id
    JOIN sys.schemas s ON s.schema_id = o.schema_id
    LEFT JOIN sys.extended_properties ep
        ON  ep.class    = 1
        AND ep.major_id = c.object_id
        AND ep.minor_id = c.column_id
        AND ep.name     = 'MS_Description'
    WHERE o.type IN ('U', 'V')
      AND c.name LIKE ?
      AND (? IS NULL OR s.name = ?)
    ORDER BY s.name, o.name, c.name;
    """
    dados = execute_query(query, (f"%{termo}%", schema_filtro, schema_filtro))
    return {
        "termo": termo,
        "schema_filtro": schema_filtro,
        "total_encontrados": len(dados),
        "resultados": dados,
    }
