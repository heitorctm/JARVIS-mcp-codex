#!/usr/bin/env python3
"""Exporta o resultado de um SELECT para Excel ou CSV local."""
from typing import Any, Dict

from app import mcp
from config import EXPORT_MAX_ROWS
from core.db import execute_query
from export.core import exportar, nome_arquivo_seguro
from export.formatos import FORMATOS
from core.sql_utils import injetar_top


@mcp.tool()
def exportar_consulta(
    query: str,
    formato: str = "xlsx",
    nome_arquivo: str = "",
    titulo: str = "",
    limite: int = 100000,
) -> Dict[str, Any]:
    """Exporta o resultado de um SELECT para um arquivo e devolve o caminho local.

    Use SEMPRE que o usuário pedir o resultado "em Excel", "em CSV", "em planilha",
    "para baixar", "como arquivo" ou "exportar". Componha o SELECT (mesma capacidade
    do executar_select), chame esta tool e mostre o caminho local retornado em `url`.

    Args:
        query: SELECT/WITH (sintaxe SQL Server — use TOP, não LIMIT).
        formato: 'xlsx' (padrão) ou 'csv'.
        nome_arquivo: nome base do arquivo (opcional, sem extensão). Vazio → usa o título/'consulta'.
        titulo: título opcional (vira o nome da aba no Excel e parte do nome do arquivo).
        limite: teto de linhas (padrão 100000; máx em EXPORT_MAX_ROWS). 0 = sem teto.

    Retorna: {url, nome_arquivo, formato, total_linhas, colunas, aviso?}.

    O arquivo pode conter dados sensíveis. Ele fica na raiz local do projeto.
    """
    if formato not in FORMATOS:
        raise ValueError(f"formato deve ser um de: {sorted(FORMATOS)}")

    # Normaliza o teto de linhas (proteção de memória). 0 = sem TOP (resultado completo).
    if limite < 0:
        limite = 100000
    elif limite > EXPORT_MAX_ROWS:
        limite = EXPORT_MAX_ROWS

    final_query, injetou = injetar_top(query, limite)
    linhas = execute_query(final_query)

    if not linhas:
        return {
            "url": None,
            "total_linhas": 0,
            "formato": formato,
            "aviso": "Consulta sem resultados — nenhum arquivo gerado.",
            "query_executada": final_query,
        }

    nome_final = nome_arquivo_seguro(nome_arquivo, titulo, formato)
    resultado = exportar(linhas, formato, nome_final, titulo)
    resultado["formato"] = formato
    resultado["query_executada"] = final_query
    if injetou and len(linhas) >= limite:
        resultado["aviso"] = (
            f"Resultado pode ter sido truncado no teto de {limite} linhas. "
            "Refine a consulta (filtros) ou aumente 'limite'."
        )
    return resultado
