#!/usr/bin/env python3
"""Tool descrever_tabela — metadados estruturais + doc dbt + amostra de uma tabela.

Só toca INFORMATION_SCHEMA / sys.* e os helpers — nenhuma regra de negócio.
Assinatura e docstring byte-idênticas ao monólito (o conector do Copilot Studio
depende do schema exato).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query
from core.sql_utils import _resolve_table


@mcp.tool()
def descrever_tabela(tabela: str, incluir_amostra: bool = True) -> Dict[str, Any]:
    """Descreve uma tabela com colunas, tipos, PK, FK, índices e amostra de dados.

    Args:
        tabela: 'schema.tabela' (ex: 'raw_sap.OINV') ou só 'tabela'. Sem schema,
            resolve sozinho se o nome existir em 1 schema; se existir em 2+
            (ex: 'de_para_lojas'), pede desambiguação com 'schema.tabela'.
        incluir_amostra: se True (padrão), traz top 5 linhas e estimativa de linhas quando disponível

    Retorna metadados estruturais + amostra de dados pra evitar adivinhação de coluna.
    Inclui a documentação do modelo dbt persistida no banco: `descricao_tabela` e o
    campo `description` em cada coluna (vêm da extended property MS_Description; `null`
    quando não há doc persistida, ex.: sources `raw_*` ou modelo ainda sem description).
    """
    schema, table_name = _resolve_table(tabela)

    columns_query = f"""
    SELECT
        COLUMN_NAME              AS column_name,
        DATA_TYPE                AS data_type,
        CHARACTER_MAXIMUM_LENGTH AS character_maximum_length,
        NUMERIC_PRECISION        AS numeric_precision,
        NUMERIC_SCALE            AS numeric_scale,
        IS_NULLABLE              AS is_nullable,
        COLUMN_DEFAULT           AS column_default,
        ORDINAL_POSITION         AS ordinal_position
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME   = ?
      AND TABLE_SCHEMA = ?
    ORDER BY ORDINAL_POSITION;
    """

    constraints_query = f"""
    SELECT
        tc.CONSTRAINT_TYPE       AS constraint_type,
        tc.CONSTRAINT_NAME       AS constraint_name,
        kcu.COLUMN_NAME          AS column_name,
        ccu.TABLE_SCHEMA         AS foreign_table_schema,
        ccu.TABLE_NAME           AS foreign_table_name,
        ccu.COLUMN_NAME          AS foreign_column_name
    FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
    LEFT JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
        ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
       AND tc.TABLE_SCHEMA    = kcu.TABLE_SCHEMA
    LEFT JOIN INFORMATION_SCHEMA.CONSTRAINT_COLUMN_USAGE ccu
        ON ccu.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
       AND ccu.TABLE_SCHEMA   = tc.TABLE_SCHEMA
    WHERE tc.TABLE_NAME   = ?
      AND tc.TABLE_SCHEMA = ?
    ORDER BY tc.CONSTRAINT_TYPE, kcu.ORDINAL_POSITION;
    """

    indexes_query = """
    SELECT
        i.name      AS indexname,
        i.type_desc AS index_type,
        STRING_AGG(c.name, ', ') WITHIN GROUP (ORDER BY ic.key_ordinal) AS columns
    FROM sys.indexes i
    JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
    JOIN sys.columns      c  ON ic.object_id = c.object_id  AND ic.column_id = c.column_id
    JOIN sys.tables       t  ON i.object_id  = t.object_id
    JOIN sys.schemas      s  ON t.schema_id  = s.schema_id
    WHERE t.name = ?
      AND s.name = ?
    GROUP BY i.name, i.type_desc
    ORDER BY i.name;
    """

    # row count rápido via sys.partitions (sem table scan)
    rowcount_query = """
    SELECT SUM(p.rows) AS total_linhas
    FROM sys.partitions p
    JOIN sys.tables  t ON t.object_id  = p.object_id
    JOIN sys.schemas s ON s.schema_id  = t.schema_id
    WHERE t.name = ?
      AND s.name = ?
      AND p.index_id IN (0, 1);
    """

    # descrição de cada coluna, persistida pelo dbt (persist_docs → MS_Description).
    # join pelo column_id (= minor_id da extended property), NÃO pelo ORDINAL_POSITION
    # do INFORMATION_SCHEMA: os dois divergem se alguma coluna foi dropada/re-adicionada.
    col_desc_query = """
    SELECT c.name AS column_name, CAST(ep.value AS NVARCHAR(MAX)) AS description
    FROM sys.columns c
    JOIN sys.objects o ON o.object_id = c.object_id
    JOIN sys.schemas s ON s.schema_id = o.schema_id
    LEFT JOIN sys.extended_properties ep
        ON  ep.class    = 1
        AND ep.major_id = c.object_id
        AND ep.minor_id = c.column_id
        AND ep.name     = 'MS_Description'
    WHERE s.name = ? AND o.name = ?;
    """

    # descrição da própria tabela/view (minor_id = 0).
    table_desc_query = """
    SELECT CAST(ep.value AS NVARCHAR(MAX)) AS description
    FROM sys.extended_properties ep
    JOIN sys.objects o ON o.object_id = ep.major_id
    JOIN sys.schemas s ON s.schema_id = o.schema_id
    WHERE ep.class = 1 AND ep.minor_id = 0 AND ep.name = 'MS_Description'
      AND s.name = ? AND o.name = ?;
    """

    columns = execute_query(columns_query, (table_name, schema))
    constraints = execute_query(constraints_query, (table_name, schema))
    indexes = execute_query(indexes_query, (table_name, schema))

    if not columns:
        raise ValueError(f"Tabela '{tabela}' não encontrada nos schemas permitidos")

    # anexa a glossa (description) a cada coluna, por nome. Colunas sem property → None.
    col_desc = {
        r["column_name"]: r["description"]
        for r in execute_query(col_desc_query, (schema, table_name))
    }
    for c in columns:
        c["description"] = col_desc.get(c["column_name"])

    table_desc_rows = execute_query(table_desc_query, (schema, table_name))
    descricao_tabela = table_desc_rows[0]["description"] if table_desc_rows else None

    primary_keys: List[str] = []
    foreign_keys: List[Dict[str, str]] = []
    for c in constraints:
        if c["constraint_type"] == "PRIMARY KEY":
            primary_keys.append(c["column_name"])
        elif c["constraint_type"] == "FOREIGN KEY":
            foreign_keys.append({
                "column": c["column_name"],
                "references": f"{c['foreign_table_schema']}.{c['foreign_table_name']}.{c['foreign_column_name']}",
            })

    resultado: Dict[str, Any] = {
        "tabela": tabela,
        "descricao_tabela": descricao_tabela,
        "colunas": columns,
        "chaves_primarias": primary_keys,
        "chaves_estrangeiras": foreign_keys,
        "indices": indexes,
        "total_colunas": len(columns),
    }

    if incluir_amostra:
        # `schema` já está resolvido (explícito ou desambiguado acima), então a
        # amostra vem sempre do schema certo — sem lookup de "primeira ocorrência".
        try:
            resultado["amostra"] = execute_query(
                f'SELECT TOP 5 * FROM "{schema}"."{table_name}"'
            )
        except Exception as e:
            resultado["amostra_erro"] = str(e)

        try:
            rowcount = execute_query(rowcount_query, (table_name, schema))
            # Views não têm partição própria. Omitir a estimativa evita indicar zero
            # para uma view com dados e evita um COUNT custoso na consulta de metadados.
            if rowcount and rowcount[0]["total_linhas"] is not None:
                resultado["total_linhas_aproximado"] = int(rowcount[0]["total_linhas"])
        except Exception:
            pass

    return resultado
