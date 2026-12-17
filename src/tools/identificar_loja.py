#!/usr/bin/env python3
"""Tool identificar_loja — resolve nome/código de loja na mart_comum.dim_loja.

Loja tem dois identificadores: `codigo_loja` (Code do @LOJAS, chave dos joins)
e `nome_loja` (label padronizado 'uf-cidade', ex.: 'rj-bonsucesso'). Esta tool
resolve um no outro a partir do que o usuário souber informar.
"""
from typing import Any, Dict, List

from app import mcp
from core.db import execute_query


@mcp.tool()
def identificar_loja(nome: str = "", codigo_loja: str = "") -> Dict[str, Any]:
    """Busca lojas em mart_comum.dim_loja por nome (LIKE) ou código (exato).

    Use quando precisar do identificador canônico de uma loja — o
    `codigo_loja`/`nome_loja` retornados são os valores EXATOS aceitos pelas
    demais tools (vendas_loja, relatorio_comissoes, relatorio_despesas):
    passe-os como vieram, sem reescrever, capitalizar ou traduzir.

    A base tem 48 lojas. O `nome_loja` é padronizado no formato 'uf-cidade'
    em minúsculas (ex.: 'rj-bonsucesso', 'mg-juiz de fora'); lojas
    operacionais/internas sem mapeamento mantêm o nome antigo do SAP
    (DIRETORIA, CSC, etc.). Busque por parte do nome ('bonsucesso') em vez
    do nome exato quando não tiver certeza.

    Siga a `acao_sugerida` do retorno:
    - 0 candidatas → nenhuma encontrada; peça o nome/código de novo (tente
      só a cidade ou a UF).
    - 1 candidata → confirme com o usuário e use o `nome_loja`/`codigo_loja`
      retornados nas chamadas seguintes.
    - 2+ candidatas → mostre a lista e peça para escolher. Nunca adivinhe.

    Args:
        nome: nome (ou parte do nome) da loja — busca LIKE %nome% em
            nome_loja ('' = não filtrar por nome).
        codigo_loja: código exato da loja (Code do @LOJAS; '' = não filtrar
            por código).

    Pelo menos um dos dois parâmetros é obrigatório.
    """
    if not (nome and nome.strip()) and not (codigo_loja and codigo_loja.strip()):
        raise ValueError(
            "Informe pelo menos um: `nome` (busca por parte do nome da loja) "
            "ou `codigo_loja` (código exato). Se o usuário só falou o nome da "
            "cidade, passe-o em `nome`."
        )

    where: List[str] = []
    params: List[Any] = []
    if nome and nome.strip():
        where.append("dl.nome_loja LIKE ?")
        params.append(f"%{nome.strip()}%")
    if codigo_loja and codigo_loja.strip():
        where.append("dl.codigo_loja = ?")
        params.append(codigo_loja.strip())

    query = f"""
    SELECT TOP 20
        dl.codigo_loja,
        dl.nome_loja
    FROM mart_comum.dim_loja dl
    WHERE {' AND '.join(where)}
    ORDER BY dl.nome_loja ASC;
    """
    rows = execute_query(query, tuple(params))

    total = len(rows)
    if total == 0:
        acao = "nenhuma encontrada — peça o nome/código de novo"
    elif total == 1:
        acao = (
            "confirme com o usuário e use "
            f"nome_loja='{rows[0]['nome_loja']}' "
            f"(codigo_loja={rows[0]['codigo_loja']}) nas chamadas seguintes"
        )
    else:
        acao = "mostre a lista e peça para escolher"

    return {
        "dados": rows,
        "total_linhas": total,
        "total_candidatos": total,
        "acao_sugerida": acao,
        "resumo": {
            "nome_buscado": nome or "(não informado)",
            "codigo_buscado": codigo_loja or "(não informado)",
            "total_candidatos": total,
            "acao_sugerida": acao,
        },
        "query_executada": query,
    }
