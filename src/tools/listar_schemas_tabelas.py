#!/usr/bin/env python3
"""Tool listar_schemas_tabelas — catálogo de schemas/tabelas visíveis ao usuário.

Só toca sys.* e os helpers — nenhuma regra de negócio. Assinatura e docstring
byte-idênticas ao monólito (o conector do Copilot Studio depende do schema exato).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


@mcp.tool()
def listar_schemas_tabelas() -> List[Dict[str, Any]]:
    """Lista os schemas e suas tabelas/views visíveis ao usuário da conexão.

    Use primeiro quando explorar o DW. Os schemas seguem o padrão do dbt:
    raw → stg → int_<dominio> → mart_<dominio>. A camada stg é materializada
    como VIEW. Nas camadas int e mart, a coluna tipo identifica VIEW ou BASE TABLE.
    Para consultas de negócio, use os objetos públicos em mart_<dominio>.

    Não há whitelist na aplicação: o que aparece aqui é exatamente o que o
    usuário do banco tem permissão de enxergar.

    Cada tabela traz `descricao` — a documentação do modelo dbt persistida no banco
    (MS_Description); `null` quando não há doc persistida (ex.: sources `raw_*`, que não
    são modelos dbt, ou modelo ainda sem description).
    """
    # via sys.objects (não INFORMATION_SCHEMA.TABLES) pra trazer a descrição da tabela
    # (MS_Description, minor_id = 0) no mesmo resultado. Para um usuário db_datareader a
    # visibilidade de metadados é a mesma.
    query = """
    SELECT
        s.name AS schema_nome,
        o.name AS tabela_nome,
        CASE WHEN o.type = 'V' THEN 'VIEW' ELSE 'BASE TABLE' END AS tipo,
        s.name + '.' + o.name AS tabela_completa,
        CAST(ep.value AS NVARCHAR(MAX)) AS descricao
    FROM sys.objects o
    JOIN sys.schemas s ON s.schema_id = o.schema_id
    LEFT JOIN sys.extended_properties ep
        ON  ep.class    = 1
        AND ep.major_id = o.object_id
        AND ep.minor_id = 0
        AND ep.name     = 'MS_Description'
    WHERE o.type IN ('U', 'V')
    ORDER BY s.name, o.name;
    """
    return execute_query(query)
