#!/usr/bin/env python3
"""Tool identificar_vendedor — resolve nome de vendedor em codigo_funcionario.

Passo OBRIGATÓRIO antes das tools "minhas_*" (minhas_vendas, meus_orcamentos,
meus_pedidos): todas exigem `codigo_funcionario`, e o nome NÃO é chave — há
12 homônimos entre os ~395 códigos do OSLP. Esta tool busca na
mart_comum.dim_funcionario e devolve os candidatos + a ação sugerida.
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query


@mcp.tool()
def identificar_vendedor(nome: str) -> Dict[str, Any]:
    """Busca vendedores por nome em mart_comum.dim_funcionario e devolve o codigo_funcionario.

    FLUXO OBRIGATÓRIO DE IDENTIFICAÇÃO — antes de chamar minhas_vendas,
    meus_orcamentos ou meus_pedidos:
    1. Chame esta tool com o nome que o usuário informou.
    2. Siga a `acao_sugerida` do retorno:
       - 0 candidatos → nenhum encontrado; peça o nome de novo (tente parte do
         nome — a busca é LIKE %nome%, sem acento e em minúsculas na base).
       - 1 candidato → confirme com o usuário ("você é <nome_completo_sap>?")
         e use o `codigo_funcionario` retornado em TODAS as chamadas seguintes.
       - 2+ candidatos → mostre a lista ao usuário (o `nome_completo_sap`
         distingue os homônimos, ex.: loja/cargo no texto) e peça para escolher.

    NUNCA adivinhe o código: há 12 nomes homônimos na base (`nome_funcionario`
    repetido com códigos diferentes) — agregar pelo nome errado mistura as
    vendas de duas pessoas. O `nome_completo_sap` (SlpName original, 100%
    único) é o desempate.

    Colunas retornadas: codigo_funcionario (a chave a usar), nome_funcionario
    (nome canônico), nome_completo_sap (texto original do SAP, único), status
    ('ativo'/'inativo') e — quando já existirem na dimensão —
    codigo_loja_atual/nome_loja_atual (loja do cadastro hoje, útil para
    desambiguar homônimos).

    Args:
        nome: nome (ou parte do nome) do vendedor. Busca LIKE %nome% em
            nome_funcionario E nome_completo_sap. Obrigatório.
    """
    if not nome or not nome.strip():
        raise ValueError(
            "Informe o nome (ou parte do nome) do vendedor a buscar."
        )
    padrao = f"%{nome.strip()}%"
    params = (padrao, padrao)

    # A dim_funcionario ganha codigo_loja_atual/nome_loja_atual na Leva 2 do
    # dbt (loja do cadastro OSLP hoje, p/ desambiguação de homônimos). Enquanto
    # o banco não tiver as colunas, o SELECT completo falha ("Invalid column
    # name") — o fallback repete a busca sem as 2 colunas de loja.
    query = """
    SELECT TOP 20
        df.codigo_funcionario,
        df.nome_funcionario,
        df.nome_completo_sap,
        df.status,
        df.codigo_loja_atual,
        df.nome_loja_atual
    FROM mart_comum.dim_funcionario df
    WHERE df.nome_funcionario LIKE ? OR df.nome_completo_sap LIKE ?
    ORDER BY df.status ASC, df.nome_funcionario ASC;
    """
    try:
        rows = execute_query(query, params)
    except Exception:
        query = """
        SELECT TOP 20
            df.codigo_funcionario,
            df.nome_funcionario,
            df.nome_completo_sap,
            df.status
        FROM mart_comum.dim_funcionario df
        WHERE df.nome_funcionario LIKE ? OR df.nome_completo_sap LIKE ?
        ORDER BY df.status ASC, df.nome_funcionario ASC;
        """
        rows = execute_query(query, params)

    total = len(rows)
    if total == 0:
        acao = "nenhum encontrado — peça o nome de novo"
    elif total == 1:
        acao = (
            "confirme com o usuário e use "
            f"codigo_funcionario={rows[0]['codigo_funcionario']} "
            "em todas as chamadas"
        )
    else:
        acao = (
            "mostre a lista (nome_completo_sap distingue homônimos) "
            "e peça para escolher"
        )

    return {
        "dados": rows,
        "total_linhas": total,
        "total_candidatos": total,
        "acao_sugerida": acao,
        "resumo": {
            "nome_buscado": nome,
            "total_candidatos": total,
            "acao_sugerida": acao,
        },
        "query_executada": query,
    }
