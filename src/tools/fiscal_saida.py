#!/usr/bin/env python3
"""Tool fiscal_saida — apuração de tributo por NF de saída sobre mart_fiscal.fato_nf_saida.

Mesmo molde de faturamento/estoque: agrega por dimensão, filtros opcionais ('' = não
informado), TOP clamp 1..1000, retorna dados/total_linhas/resumo/query_executada.
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Eixos de agrupamento. join/select/group como em _DIMENSOES_FATURAMENTO — é aqui que o
# fato fiscal se conecta às dimensões compartilhadas (mart_comum.dim_*).
_DIMENSOES_FISCAL = {
    "filial": {
        "join": "LEFT JOIN mart_comum.dim_filial df ON df.id_filial = fn.id_filial",
        "select": "df.nome_filial AS filial",
        "group": "df.nome_filial",
    },
    "cliente": {
        "join": "LEFT JOIN mart_comum.dim_parceiro dp ON dp.codigo_parceiro = fn.codigo_parceiro",
        # uf entra junto: eixo do ICMS interestadual
        "select": "dp.nome_parceiro AS cliente, dp.uf AS uf_cliente",
        "group": "dp.nome_parceiro, dp.uf",
    },
    "item": {
        "join": "LEFT JOIN mart_comum.dim_item di ON di.codigo_item = fn.codigo_item",
        "select": "di.nome_item AS item, di.nome_familia AS familia",
        "group": "di.nome_item, di.nome_familia",
    },
    "ncm": {
        "join": "",
        "select": "fn.codigo_ncm, fn.descricao_ncm",
        "group": "fn.codigo_ncm, fn.descricao_ncm",
    },
    "cfop": {
        "join": "",
        "select": "fn.cfop",
        "group": "fn.cfop",
    },
    "cst": {
        # CST de ICMS (icms_cst): a fato não tem mais coluna 'cst' única — a expansão
        # fiscal criou 9 colunas <familia>_cst; ICMS é a família principal do eixo.
        "join": "",
        "select": "fn.icms_cst AS cst",
        "group": "fn.icms_cst",
    },
}


@mcp.tool()
def fiscal_saida(
    agrupar_por: str = "filial",
    data_inicio: str = "",
    data_fim: str = "",
    filtro_ncm: str = "",
    filtro_cfop: str = "",
    filtro_cst: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Apuração FISCAL de NF de saída sobre mart_fiscal.fato_nf_saida (grão de linha).

    Responde "quanto de imposto saiu, sobre o quê (NCM/CFOP/CST), pra quem, de qual filial".
    NÃO confundir com `faturamento` (mart_vendas.fato_vendas = receita líquida COMERCIAL,
    com filtros do BI). Este fato é FISCAL: inclui TODAS as NF de saída (sem a whitelist
    comercial), valores informados como na NF (cancelado é flag, sem sinal).

    De onde vêm os dados:
      - NCM: do cadastro do item (OITM.NCMCode → ONCM); é o NCM atual do produto.
      - ICMS/PIS/COFINS/FCP (base, alíquota, valor): da INV4 (imposto por linha por tributo).
      - CFOP/CST: da linha da NF (INV1). Data = data_emissao (DocDate, mês fiscal).
    Conecta às dimensões: dim_item (família/NCM), dim_parceiro (cliente + UF → ICMS
    interestadual), dim_filial, dim_data.

    Métricas: base/valor somados (SUM); alíquota é média (AVG) do grupo — aproximação,
    pois mistura linhas de alíquotas diferentes.

    Args:
        agrupar_por: 'filial', 'cliente', 'item', 'ncm', 'cfop' ou 'cst' (padrão 'filial')
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        filtro_ncm:  filtra por código NCM, busca parcial (LIKE). '' = todos.
        filtro_cfop: filtra por CFOP exato (ex.: '5102'). '' = todos.
        filtro_cst:  filtra o CST de ICMS (icms_cst); para CST de outras famílias
            (pis_cst, cofins_cst, ipi_cst…) use executar_select. '' = todos.
        top: máximo de linhas retornadas (padrão 50, máx 1000)
    """
    if agrupar_por not in _DIMENSOES_FISCAL:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_FISCAL.keys())}"
        )
    cfg = _DIMENSOES_FISCAL[agrupar_por]

    where: List[str] = []
    params: List[Any] = []
    if data_inicio:
        where.append("fn.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fn.data <= ?")
        params.append(data_fim)
    if filtro_ncm:
        where.append("fn.codigo_ncm LIKE ?")
        params.append(f"%{filtro_ncm}%")
    if filtro_cfop:
        where.append("fn.cfop = ?")
        params.append(filtro_cfop)
    if filtro_cst:
        where.append("fn.icms_cst = ?")
        params.append(filtro_cst)

    where_clause = " AND ".join(where) if where else "1=1"

    query = f"""
    SELECT TOP {max(1, min(int(top), 1000))}
        {cfg['select']},
        COUNT(DISTINCT CONCAT(fn.tipo_documento, '|', fn.doc_entry, '|', fn.numero_linha)) AS qtd_linhas,
        SUM(fn.icms_base_calculo) AS icms_base_calculo,
        AVG(fn.icms_aliquota) AS icms_aliquota_media,
        SUM(fn.icms_valor) AS icms_valor,
        SUM(fn.pis_valor) AS pis_valor,
        SUM(fn.cofins_valor) AS cofins_valor,
        SUM(fn.fcp_valor) AS fcp_valor,
        SUM(fn.total_impostos) AS total_impostos
    FROM mart_fiscal.fato_nf_saida fn
    {cfg['join']}
    WHERE {where_clause}
    GROUP BY {cfg['group']}
    ORDER BY SUM(fn.icms_valor) DESC;
    """

    rows = execute_query(query, tuple(params))

    total_icms = sum(float(r.get("icms_valor") or 0) for r in rows)
    total_imp = sum(float(r.get("total_impostos") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "filtros": {
                "ncm": filtro_ncm or "todos",
                "cfop": filtro_cfop or "todos",
                "cst": filtro_cst or "todos",
            },
            "total_icms": round(total_icms, 2),
            "total_impostos": round(total_imp, 2),
        },
        "query_executada": query,
    }
