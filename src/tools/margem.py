#!/usr/bin/env python3
"""Tool de margem — margem de contribuição agregada sobre mart_vendas.fato_vendas.

Responde "média da margem" / "margem do período" / "margem por loja/família/classe…":
margem % = SUM(margem_contribuicao_valor) / SUM(total_linha) sobre os mesmos filtros
(média ponderada — NÃO a média simples das margens de linha).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# joins de dimensão (todos LEFT JOIN na fato; aliases fixos reusados por
# agrupamento E por filtro, então cada join entra no máximo uma vez na query).
_JOINS = {
    "item": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
    "loja": "LEFT JOIN mart_comum.dim_loja dl ON dl.codigo_loja = fv.codigo_loja",
    "func": "LEFT JOIN mart_comum.dim_funcionario df ON df.codigo_funcionario = fv.codigo_funcionario",
    "parc": "LEFT JOIN mart_comum.dim_parceiro dp ON dp.codigo_parceiro = fv.codigo_parceiro",
}

# dimensões de agrupamento. 'total' = um único número p/ o filtro inteiro (sem GROUP BY).
_DIMENSOES_MARGEM = {
    "total":      {"select": "'total' AS escopo",                                "group": "",                               "joins": []},
    "mes":        {"select": "CONVERT(char(7), fv.data, 120) AS mes",            "group": "CONVERT(char(7), fv.data, 120)", "joins": []},
    "loja":       {"select": "dl.nome_loja AS loja",                             "group": "dl.nome_loja",                   "joins": ["loja"]},
    # vendedor agrupa TAMBÉM por codigo_funcionario (exposto no SELECT): só o nome
    # funde homônimos — um mesmo nome com 2+ codigo_funcionario no SAP (ex: 'daniela
    # videira') aparece em 1 linha por código, preservando a rastreabilidade por
    # matrícula (mesmo padrão do faturamento com meta).
    "vendedor":   {"select": "fv.codigo_funcionario AS codigo_funcionario, df.nome_funcionario AS vendedor", "group": "fv.codigo_funcionario, df.nome_funcionario", "joins": ["func"]},
    "cliente":    {"select": "dp.nome_parceiro AS cliente",                      "group": "dp.nome_parceiro",               "joins": ["parc"]},
    "item":       {"select": "di.nome_item AS item, di.nome_familia AS familia", "group": "di.nome_item, di.nome_familia",  "joins": ["item"]},
    "familia":    {"select": "di.nome_familia AS familia",                       "group": "di.nome_familia",                "joins": ["item"]},
    "classe":     {"select": "di.nome_classe AS classe",                         "group": "di.nome_classe",                 "joins": ["item"]},
    "sub_classe": {"select": "di.nome_sub_classe AS sub_classe",                 "group": "di.nome_sub_classe",             "joins": ["item"]},
    "grupo_item": {"select": "di.nome_grupo_item AS grupo_item",                 "group": "di.nome_grupo_item",             "joins": ["item"]},
    "grupo_vab":  {"select": "di.grupo_vab AS grupo_vab",                        "group": "di.grupo_vab",                   "joins": ["item"]},
    "kit_carga":  {"select": "fv.kit_carga",                                     "group": "fv.kit_carga",                   "joins": []},
}


@mcp.tool()
def margem(
    agrupar_por: str = "total",
    data_inicio: str = "",
    data_fim: str = "",
    kit_carga: str = "",
    filtro_familia: str = "",
    filtro_classe: str = "",
    filtro_loja: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Margem de contribuição agregada da mart_vendas.fato_vendas.

    USE ESTA TOOL para perguntas sobre **margem** de venda: "média da margem",
    "margem do período", "margem %", "qual a margem por loja/família/classe/
    vendedor/cliente/mês". A margem % é a **soma da margem dividida pelo total**:
    margem_pct = SUM(margem_contribuicao_valor) / SUM(total_linha), sobre os mesmos
    filtros — é a média ponderada correta (NÃO a média simples das margens de linha).

    Consome a fato canônica (filtros do BI já aplicados). Retorna, por grupo, os
    TRÊS números: `margem_total` (R$ = a SOMA de margem_contribuicao_valor),
    `faturamento` (R$ = O TOTAL = soma de total_linha, o denominador) e `margem_pct`
    (% = margem_total / faturamento). Também traz `qtd_documentos`. Para o número
    único do período, use agrupar_por='total'.

    Margem a **custo da lista 178 do dia da venda** — o custo que o SAP congelou na
    nota (INV1.U_MARGEM); reajuste posterior da lista não muda venda passada.
    Cuidados (sinalize ao responder):
    - SÓ NF de venda tem margem; **devolução vem com margem NULL** (não é venda). A
      devolução ainda reduz o faturamento (total_linha negativo), então em recortes
      com muita devolução a margem % sobe um pouco (numerador só NF, denominador líquido).
    - Linha de NF sem a margem do SAP (situacao_margem <> 'preenchida' na fato — raro)
      também fica fora do numerador e dentro do denominador.
    - **Não capta bonificação de fornecedor**: margem pode vir negativa e a venda
      ainda ser lucrativa — é esperado, não erro.
    - Custo placeholder 1,00 na lista no dia da venda → margens perto de 100% são suspeitas.
    - Distinta de lucro_bruto (que usa custo de estoque INMPrice).

    Args:
        agrupar_por: 'total' (número único do período), 'mes', 'loja', 'vendedor',
            'cliente', 'item', 'familia', 'classe', 'sub_classe', 'grupo_item',
            'grupo_vab' ou 'kit_carga' (padrão 'total')
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        kit_carga:   'varejo', 'atacado' ou 'não classificado' (opcional; '' = todos)
        filtro_familia: filtra por nome da família do item (LIKE; '' = todas)
        filtro_classe:  filtra por nome da classe do item (LIKE; '' = todas)
        filtro_loja:    filtra por nome da loja (LIKE; '' = todas)
        top: máximo de grupos retornados (padrão 50)
    """
    if agrupar_por not in _DIMENSOES_MARGEM:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_MARGEM.keys())}"
        )
    cfg = _DIMENSOES_MARGEM[agrupar_por]

    where: List[str] = []
    params: List[Any] = []
    joins_needed: List[str] = list(cfg["joins"])

    if data_inicio:
        where.append("fv.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data <= ?")
        params.append(data_fim)
    if kit_carga:
        where.append("fv.kit_carga = ?")
        params.append(kit_carga)
    if filtro_familia:
        where.append("di.nome_familia LIKE ?")
        params.append(f"%{filtro_familia}%")
        joins_needed.append("item")
    if filtro_classe:
        where.append("di.nome_classe LIKE ?")
        params.append(f"%{filtro_classe}%")
        joins_needed.append("item")
    if filtro_loja:
        where.append("dl.nome_loja LIKE ?")
        params.append(f"%{filtro_loja}%")
        joins_needed.append("loja")

    where_clause = " AND ".join(where) if where else "1=1"

    # joins únicos, ordem estável (dict.fromkeys dedup preservando ordem)
    join_sql = "\n    ".join(_JOINS[j] for j in dict.fromkeys(joins_needed))

    if not cfg["group"]:
        group_clause = order_clause = ""
    elif agrupar_por == "mes":
        group_clause = f"GROUP BY {cfg['group']}"
        order_clause = "ORDER BY CONVERT(char(7), fv.data, 120)"
    else:
        group_clause = f"GROUP BY {cfg['group']}"
        order_clause = "ORDER BY SUM(fv.margem_contribuicao_valor) DESC"

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']},
        COUNT(DISTINCT CONCAT(fv.tipo_documento, '|', fv.doc_entry)) AS qtd_documentos,
        SUM(fv.total_linha) AS faturamento,
        SUM(fv.margem_contribuicao_valor) AS margem_total,
        ROUND(100.0 * SUM(fv.margem_contribuicao_valor)
              / NULLIF(SUM(fv.total_linha), 0), 2) AS margem_pct
    FROM mart_vendas.fato_vendas fv
    {join_sql}
    WHERE {where_clause}
    {group_clause}
    {order_clause};
    """

    rows = execute_query(query, tuple(params))

    # resumo do que foi exibido (exato quando agrupar_por='total'; nos demais é
    # a soma dos grupos retornados — top N pode truncar a cauda).
    fat_total = sum(float(r.get("faturamento") or 0) for r in rows)
    margem_total = sum(float(r.get("margem_total") or 0) for r in rows)
    margem_pct = round(100.0 * margem_total / fat_total, 2) if fat_total else None
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "kit_carga": kit_carga or "todos",
            "filtros": {
                "familia": filtro_familia or "todas",
                "classe": filtro_classe or "todas",
                "loja": filtro_loja or "todas",
            },
            "faturamento_total": round(fat_total, 2),
            "margem_total": round(margem_total, 2),
            "margem_pct": margem_pct,
        },
        "query_executada": query,
    }
