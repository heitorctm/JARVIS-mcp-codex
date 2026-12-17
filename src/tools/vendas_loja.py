#!/usr/bin/env python3
"""Tool de vendas por LOJA — recorte obrigatório de loja sobre mart_vendas.fato_vendas.

Diferença para a tool `faturamento`: aqui a LOJA é a entidade central e o filtro
`codigo_loja` é INEGOCIÁVEL (sem default, sempre no WHERE). O caso de uso típico
é o gestor da loja olhando a própria operação — ranking da equipe de vendedores
(com meta e margem), mix de itens/famílias/clientes, evolução mensal e o drill
de UM vendedor da equipe (`filtro_vendedor`) — sem risco de vazar número de
outra loja por esquecimento de filtro.

O agrupamento por vendedor expõe codigo_funcionario + nome (homônimos existem no
SAP — ex.: mesmo nome com 2 matrículas — e cada matrícula é uma linha).
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Dimensões de agrupamento DENTRO da loja. 'total' agrega a loja inteira em 1 linha.
_DIMENSOES_VENDAS_LOJA = {
    "vendedor": {
        "join": "LEFT JOIN mart_comum.dim_funcionario df ON df.codigo_funcionario = fv.codigo_funcionario",
        # codigo + nome de propósito: há homônimos no SAP (mesmo nome, 2+ matrículas);
        # cada codigo_funcionario é uma linha — preserva a rastreabilidade por matrícula.
        "select": "fv.codigo_funcionario, df.nome_funcionario AS vendedor",
        "group": "fv.codigo_funcionario, df.nome_funcionario",
    },
    "item": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        "select": "fv.codigo_item, di.nome_item AS item, di.nome_familia AS familia",
        "group": "fv.codigo_item, di.nome_item, di.nome_familia",
    },
    "familia": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fv.codigo_item",
        # ~60% do catálogo não tem família no cadastro — o ISNULL agrupa essas
        # linhas como '(sem familia)' em vez de sumir com o faturamento delas.
        "select": "ISNULL(di.nome_familia, '(sem familia)') AS familia",
        "group": "ISNULL(di.nome_familia, '(sem familia)')",
    },
    "cliente": {
        "join": "LEFT JOIN mart_comum.dim_parceiro dp ON dp.codigo_parceiro = fv.codigo_parceiro",
        "select": "fv.codigo_parceiro, dp.nome_parceiro AS cliente",
        "group": "fv.codigo_parceiro, dp.nome_parceiro",
    },
    "mes": {
        "join": "",
        # CONVERT(char(7), ..., 120) = 'YYYY-MM' — compatível com SQL Server 2019.
        "select": "CONVERT(char(7), fv.data, 120) AS mes",
        "group": "CONVERT(char(7), fv.data, 120)",
    },
    "total": {
        "join": "",
        "select": "MAX(fv.codigo_loja) AS codigo_loja",
        "group": "",  # sem GROUP BY: agregação da loja inteira em 1 linha
    },
}


@mcp.tool()
def vendas_loja(
    codigo_loja: str,
    agrupar_por: str = "vendedor",
    incluir_meta: bool = False,
    incluir_margem: bool = False,
    filtro_vendedor: int = -1,
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Vendas de UMA loja específica a partir de mart_vendas.fato_vendas.

    A loja é a ENTIDADE desta tool: `codigo_loja` é obrigatório e todo número
    retornado já vem restrito a ela. Usos esperados do gestor da loja:
    - ranking da equipe: agrupar_por='vendedor' (padrão), com incluir_meta=True
      (meta somada do período) e/ou incluir_margem=True (a margem que cada
      vendedor está colocando);
    - mix de produto da loja: agrupar_por='item' (cada item já vem com a
      família) ou 'familia' (agregado por família);
    - carteira de clientes: agrupar_por='cliente';
    - drill de UM vendedor da equipe: filtro_vendedor (codigo_funcionario da
      identificar_vendedor) combinado com qualquer agrupamento — ex.: "o que
      o João vendeu, por item", "a margem da Maria por família".

    Consome a fato canônica do DW (filtros do BI já aplicados) e a métrica é
    `total_linha` com o sinal líquido da fato (NF +1, devolução/estorno −1):
    SUM entrega o faturamento líquido sem CASE adicional.

    Args:
        codigo_loja: código da loja (obrigatório, match exato — ex.: '07').
        agrupar_por: 'vendedor' (padrão — codigo + nome, homônimos viram linhas
            separadas por matrícula), 'item' (com família), 'familia',
            'cliente', 'mes' (YYYY-MM) ou 'total' (1 linha com o consolidado).
        incluir_meta: se True e agrupar_por='vendedor', traz meta_total por
            vendedor (SUM de meta_diaria da fato_metas no mesmo período).
            Ignorado nos demais agrupamentos.
        incluir_margem: se True, cada linha ganha `margem_total` (R$ = SUM de
            margem_contribuicao_valor, a custo da lista 178 do dia da venda —
            congelado na nota pelo SAP) e `margem_pct` (% = 100 × margem /
            faturamento — média ponderada correta; NUNCA faça média simples
            dos % de linha). Ao ler: devolução não tem margem (NULL); margem
            perto de 100% = suspeita de custo placeholder na lista; negativa
            pode ser normal (bonificação de fornecedor não entra no cálculo).
        filtro_vendedor: codigo_funcionario para restringir a UM vendedor
            (-1 = todos). Obtenha o código com identificar_vendedor — o nome
            não é chave (há homônimos).
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        top: máximo de linhas retornadas (padrão 50, máx 1000)
    """
    if not codigo_loja or not codigo_loja.strip():
        raise ValueError("codigo_loja é obrigatório (a tool é o recorte de UMA loja).")
    codigo_loja = codigo_loja.strip()
    if agrupar_por not in _DIMENSOES_VENDAS_LOJA:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_VENDAS_LOJA.keys())}"
        )
    cfg = _DIMENSOES_VENDAS_LOJA[agrupar_por]

    # O filtro de loja é INEGOCIÁVEL: primeiro predicado, sempre presente.
    where: List[str] = ["fv.codigo_loja = ?"]
    params: List[Any] = [codigo_loja]
    if filtro_vendedor != -1:
        where.append("fv.codigo_funcionario = ?")
        params.append(int(filtro_vendedor))
    if data_inicio:
        where.append("fv.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where)

    meta_select = ""
    if incluir_meta and agrupar_por == "vendedor":
        # Subquery escalar CORRELACIONADA por codigo_funcionario (mesmo padrão da
        # tool `faturamento`): a meta é calculada uma vez por grupo, sem cruzar
        # com as linhas de fato_vendas — evita o fan-out do LEFT JOIN, que
        # multiplicava a meta pelo nº de linhas de venda do vendedor.
        # ISNULL → vendedor sem meta no período retorna 0 em vez de NULL.
        # fv.codigo_funcionario já está no GROUP BY do agrupamento 'vendedor'.
        meta_where = ["fm.codigo_funcionario = fv.codigo_funcionario"]
        meta_params: List[Any] = []
        if data_inicio:
            meta_where.append("fm.data >= ?")
            meta_params.append(data_inicio)
        if data_fim:
            meta_where.append("fm.data <= ?")
            meta_params.append(data_fim)
        meta_select = (
            ", ISNULL((SELECT SUM(fm.meta_diaria) FROM mart_vendas.fato_metas fm"
            f" WHERE {' AND '.join(meta_where)}), 0) AS meta_total"
        )
        # A subquery escalar aparece no SELECT, ANTES do WHERE externo —
        # seus parâmetros precisam vir na frente da lista.
        params = meta_params + params

    # Margem: mesmos números e convenção da tool `margem` (margem_total em R$,
    # margem_pct = 100 × soma/soma com NULLIF). Sem parâmetros novos no SQL.
    margem_select = ""
    if incluir_margem:
        margem_select = (
            ", SUM(fv.margem_contribuicao_valor) AS margem_total"
            ", ROUND(100.0 * SUM(fv.margem_contribuicao_valor)"
            " / NULLIF(SUM(fv.total_linha), 0), 2) AS margem_pct"
        )

    group_clause = f"GROUP BY {cfg['group']}" if cfg["group"] else ""
    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']},
        COUNT(DISTINCT CONCAT(fv.tipo_documento, '|', fv.doc_entry)) AS qtd_documentos,
        SUM(fv.total_linha) AS faturamento
        {meta_select}
        {margem_select}
    FROM mart_vendas.fato_vendas fv
    {cfg['join']}
    WHERE {where_clause}
    {group_clause}
    ORDER BY {"mes ASC" if agrupar_por == "mes" else "SUM(fv.total_linha) DESC"};
    """

    rows = execute_query(query, tuple(params))

    total_geral = sum(float(r.get("faturamento") or 0) for r in rows)
    resumo: Dict[str, Any] = {
        "codigo_loja": codigo_loja,
        "agrupar_por": agrupar_por,
        "filtro_vendedor": filtro_vendedor if filtro_vendedor != -1 else "todos",
        "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
        "meta": "incluída" if (incluir_meta and agrupar_por == "vendedor") else "não incluída",
        "total_faturamento": round(total_geral, 2),
    }
    if incluir_margem:
        margem_geral = sum(float(r.get("margem_total") or 0) for r in rows)
        resumo["total_margem"] = round(margem_geral, 2)
        resumo["margem_pct_geral"] = (
            round(100.0 * margem_geral / total_geral, 2) if total_geral else None
        )
        resumo["nota_margem"] = (
            "margem a custo da lista 178 do dia da venda; devolução não tem margem; "
            "% = soma da margem / soma do faturamento (não média simples)"
        )
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": resumo,
        "query_executada": query,
    }
