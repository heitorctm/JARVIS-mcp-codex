#!/usr/bin/env python3
"""Tool de financeiro — saldo/movimento contábil agregado sobre mart_financeiro.fato_lancamentos_contabeis.

Mesmo padrão de faturamento.py/estoque.py: dict de dimensões + filtros aplicados
sobre a fato canônica do razão (o grão é a LINHA de lançamento JDT1).

Escopo deliberadamente AGREGADO por conta/grupo/filial/período. NÃO entrega
"a receber/a pagar por CLIENTE": na fato, `codigo_parceiro` é a contrapartida
POLIMÓRFICA (nos maiores baldes de 'contas a receber' são códigos de conta com
`nome_parceiro` vazio), então quebra por parceiro produziria lixo. Aging por
cliente exigiria mart_financeiro.fato_contas_receber, que não existe no dbt.
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Dimensões de agrupamento do razão. `filial` traz o nome via dim_filial
# (a fato guarda só id_filial, que é 100% preenchido — corte confiável de loja
# no financeiro é por FILIAL, não por loja comercial).
_DIMENSOES_FINANCEIRO = {
    "grupo_conta": {
        "join": "",
        "select": "fp.grupo_conta",
        "group": "fp.grupo_conta",
    },
    "conta": {
        "join": "",
        "select": "fp.conta_contabil, fp.nome_conta",
        "group": "fp.conta_contabil, fp.nome_conta",
    },
    "filial": {
        "join": "LEFT JOIN mart_comum.dim_filial dfil ON dfil.id_filial = fp.id_filial",
        "select": "fp.id_filial, dfil.nome_filial AS filial",
        "group": "fp.id_filial, dfil.nome_filial",
    },
}


@mcp.tool()
def financeiro(
    agrupar_por: str = "grupo_conta",
    grupo_conta: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    id_filial: int = -1,
    incluir_intercompany: bool = False,
    top: int = 50,
) -> Dict[str, Any]:
    """Saldo e movimento contábil agregado a partir de mart_financeiro.fato_lancamentos_contabeis (razão).

    Use para perguntas de financeiro/contabilidade: saúde por grupo de conta
    (caixa/banco, contas a receber, contas a pagar, estoque, receita, custo,
    despesa, impostos...), saldo/movimento por conta ou por filial, em um período.

    Métricas retornadas por grupo:
    - debito, credito: somas das colunas (positivas no SAP)
    - movimento: SUM(débito − crédito)
    - saldo: SUM(saldo_natureza) — já com o sinal correto pela natureza da conta
      (ativo/despesa positivam no débito; passivo/receita no crédito)

    Args:
        agrupar_por: 'grupo_conta' (padrão), 'conta' ou 'filial'
        grupo_conta: filtra um grupo (ex: 'contas a receber', 'contas a pagar',
            'caixa/banco', 'estoque', 'receita', 'custo', 'despesa',
            'impostos a recolher', 'tributos a recuperar', 'demais ativos',
            'demais passivos', 'compensação'). '' = todos os grupos.
        data_inicio: YYYY-MM-DD (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD (opcional; '' = sem fim)
        id_filial:   filtra uma filial pelo id (int). -1 = todas as filiais.
        incluir_intercompany: se False (padrão), exclui lançamentos intercompany
            (grupo 111, exceto filial 9) — coerente com o filtro do BI. True traz tudo.
        top: máximo de linhas retornadas (padrão 50, máx 1000)

    NÃO faz aging/'a receber por cliente': a fato é o razão por linha; a quebra
    confiável é por conta/grupo/filial. Para inadimplência por parceiro seria
    preciso fato_contas_receber (não existe).
    """
    if agrupar_por not in _DIMENSOES_FINANCEIRO:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_FINANCEIRO.keys())}"
        )
    cfg = _DIMENSOES_FINANCEIRO[agrupar_por]

    where: List[str] = []
    params: List[Any] = []
    if grupo_conta:
        where.append("fp.grupo_conta = ?")
        params.append(grupo_conta)
    if data_inicio:
        where.append("fp.data >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fp.data <= ?")
        params.append(data_fim)
    if id_filial >= 0:
        where.append("fp.id_filial = ?")
        params.append(int(id_filial))
    if not incluir_intercompany:
        # Excluir intercompany = remover as linhas marcadas como tal. O valor real
        # da coluna é 'sim'/'não' (COM acento) e a collation do banco é
        # accent-sensitive, então "= 'nao'" (sem acento) NÃO casava nada e zerava
        # o resultado. Usamos "<> 'sim'" porque 'sim' não tem acento — robusto a
        # qualquer variação de acento/casing no valor 'não'.
        where.append("fp.eh_intercompany <> 'sim'")

    where_clause = " AND ".join(where) if where else "1=1"
    top_n = max(1, min(int(top), 1000))

    query = f"""
    SELECT TOP {top_n}
        {cfg['select']},
        COUNT(*) AS linhas,
        SUM(fp.debito) AS debito,
        SUM(fp.credito) AS credito,
        SUM(fp.movimento_contabil) AS movimento,
        SUM(fp.saldo_natureza) AS saldo
    FROM mart_financeiro.fato_lancamentos_contabeis fp
    {cfg['join']}
    WHERE {where_clause}
    GROUP BY {cfg['group']}
    ORDER BY ABS(SUM(fp.movimento_contabil)) DESC;
    """

    rows = execute_query(query, tuple(params))

    total_movimento = sum(float(r.get("movimento") or 0) for r in rows)
    total_saldo = sum(float(r.get("saldo") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "agrupar_por": agrupar_por,
            "grupo_conta": grupo_conta or "todos",
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "id_filial": id_filial if id_filial >= 0 else "todas",
            "intercompany": "incluído" if incluir_intercompany else "excluído",
            "movimento_total": round(total_movimento, 2),
            "saldo_total": round(total_saldo, 2),
        },
        "query_executada": query,
    }
