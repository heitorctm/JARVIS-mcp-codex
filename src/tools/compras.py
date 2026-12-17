#!/usr/bin/env python3
"""Tool de compras — CURADORIA DE CUSTO sobre mart_compras.wide_custo_vs_preco_compra.

Propósito: NÃO é reporting de gasto (isso é a fato_compras, fato transacional). É
achar onde o custo da lista 178 está PLACEHOLDER (0/1) ou DIVERGENTE do último
preço pago, para a equipe corrigir o cadastro — custo que depois alimenta a
MARGEM (orçamentos) e a valoração de estoque. Aqui o dado "sujo" é o ALVO, não
um defeito: a tool produz a fila de itens a sanear.

Cobertura medida (jun/2026): de 2.233 itens, 945 têm compra real, 354 têm
comparação válida (custo>1 E compra), 1.815 têm custo placeholder. Por isso o
relatório default é o que aponta o trabalho a fazer.
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Dimensões do panorama (saúde da curadoria por agrupamento).
_DIMENSOES_PANORAMA = {
    "familia":    {"col": "fp.nome_familia", "null": "(sem familia)", "join": ""},
    "classe":     {"col": "fp.nome_classe",  "null": "(sem classe)",  "join": ""},
    "fornecedor": {
        "col": "dpf.nome_parceiro",
        "null": "(sem fornecedor)",
        "join": "LEFT JOIN mart_comum.dim_parceiro dpf ON dpf.codigo_parceiro = fp.codigo_fornecedor",
    },
}

# Joins usados nos relatórios de detalhe (item p/ nome, parceiro p/ fornecedor).
_JOINS_DETALHE = (
    "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fp.codigo_item "
    "LEFT JOIN mart_comum.dim_parceiro dpf ON dpf.codigo_parceiro = fp.codigo_fornecedor"
)


@mcp.tool()
def compras(
    relatorio: str = "custo_a_corrigir",
    agrupar_por: str = "familia",
    filtro_familia: str = "",
    delta_minimo: float = 20.0,
    top: int = 50,
) -> Dict[str, Any]:
    """Curadoria de custo de compra a partir de mart_compras.wide_custo_vs_preco_compra.

    Compara o ÚLTIMO preço de compra de cada item com o custo cadastrado na lista
    178 (custo XML) e aponta o que precisa ser corrigido. Serve para sanear o
    custo que alimenta a margem.

    Relatórios (`relatorio`):
    - 'custo_a_corrigir' (padrão): itens com custo placeholder (<= 1) MAS com
        último preço de compra real → existe preço para usar como custo correto.
        Saída: item, família, custo atual (placeholder), preço sugerido (última
        compra), fornecedor, data, NF. Ordenado pelo preço (maior impacto primeiro).
    - 'divergencia': itens com custo real (> 1) E compra real, cujo desvio
        |delta_percentual| >= delta_minimo → custo possivelmente desatualizado.
        Ordenado pelo |desvio|.
    - 'panorama': contagem de saúde por dimensão (itens, placeholder, sem compra,
        comparáveis, a corrigir) — para acompanhar o progresso da curadoria.

    Args:
        relatorio: 'custo_a_corrigir' | 'divergencia' | 'panorama'
        agrupar_por: só 'panorama' — 'familia' (padrão), 'classe' ou 'fornecedor'
        filtro_familia: filtra os relatórios de detalhe por nome de família (LIKE). '' = todas.
        delta_minimo: só 'divergencia' — desvio mínimo em % (padrão 20.0).
        top: máximo de linhas (padrão 50, máx 1000).
    """
    if relatorio not in ("custo_a_corrigir", "divergencia", "panorama"):
        raise ValueError(
            "relatorio deve ser: 'custo_a_corrigir', 'divergencia' ou 'panorama'"
        )
    top_n = max(1, min(int(top), 1000))
    params: List[Any] = []

    # ── Panorama: saúde da curadoria por dimensão ────────────────────────
    if relatorio == "panorama":
        if agrupar_por not in _DIMENSOES_PANORAMA:
            raise ValueError(f"agrupar_por deve ser um de: {list(_DIMENSOES_PANORAMA.keys())}")
        cfg = _DIMENSOES_PANORAMA[agrupar_por]
        dim_expr = f"ISNULL({cfg['col']}, '{cfg['null']}')"
        query = f"""
        SELECT TOP {top_n}
            {dim_expr} AS {agrupar_por},
            COUNT(*) AS itens,
            SUM(CASE WHEN fp.custo_lista <= 1 THEN 1 ELSE 0 END) AS placeholder,
            SUM(CASE WHEN fp.ultimo_preco_compra IS NULL THEN 1 ELSE 0 END) AS sem_compra,
            SUM(CASE WHEN fp.custo_lista > 1 AND fp.ultimo_preco_compra IS NOT NULL THEN 1 ELSE 0 END) AS comparaveis,
            SUM(CASE WHEN fp.custo_lista <= 1 AND fp.ultimo_preco_compra IS NOT NULL THEN 1 ELSE 0 END) AS a_corrigir
        FROM mart_compras.wide_custo_vs_preco_compra fp
        {cfg['join']}
        GROUP BY {dim_expr}
        ORDER BY a_corrigir DESC, itens DESC;
        """
        rows = execute_query(query, tuple(params))
        return {
            "dados": rows,
            "total_linhas": len(rows),
            "resumo": {"relatorio": relatorio, "agrupar_por": agrupar_por},
            "query_executada": query,
        }

    # ── Relatórios de detalhe (custo_a_corrigir / divergencia) ───────────
    if relatorio == "custo_a_corrigir":
        where = ["fp.custo_lista <= 1", "fp.ultimo_preco_compra IS NOT NULL"]
        select = """
            fp.codigo_item, di.nome_item, fp.nome_familia AS familia,
            fp.custo_lista AS custo_atual,
            fp.ultimo_preco_compra AS preco_sugerido,
            fp.diferenca_absoluta,
            dpf.nome_parceiro AS fornecedor,
            fp.data_ultima_compra, fp.numero_nf"""
        order = "fp.ultimo_preco_compra DESC"
    else:  # divergencia
        where = [
            "fp.custo_lista > 1",
            "fp.ultimo_preco_compra IS NOT NULL",
            "ABS(fp.delta_percentual) >= ?",
        ]
        params.append(float(delta_minimo))
        select = """
            fp.codigo_item, di.nome_item, fp.nome_familia AS familia,
            fp.custo_lista, fp.ultimo_preco_compra, fp.delta_percentual,
            dpf.nome_parceiro AS fornecedor, fp.data_ultima_compra"""
        order = "ABS(fp.delta_percentual) DESC"

    if filtro_familia:
        where.append("fp.nome_familia LIKE ?")
        params.append(f"%{filtro_familia}%")

    where_clause = " AND ".join(where)
    query = f"""
    SELECT TOP {top_n}
        {select}
    FROM mart_compras.wide_custo_vs_preco_compra fp
    {_JOINS_DETALHE}
    WHERE {where_clause}
    ORDER BY {order};
    """
    rows = execute_query(query, tuple(params))

    resumo: Dict[str, Any] = {
        "relatorio": relatorio,
        "familia_filtro": filtro_familia or "todas",
    }
    if relatorio == "divergencia":
        resumo["delta_minimo_pct"] = delta_minimo

    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": resumo,
        "query_executada": query,
    }
