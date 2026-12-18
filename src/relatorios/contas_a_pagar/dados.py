#!/usr/bin/env python3
"""Camada de DADOS do relatório de contas a pagar — queries + contexto.

Toda a informação do relatório sai daqui: queries parametrizadas (`?`) sobre o
mart_financeiro (fato_contas_a_pagar / fato_baixas_contas_a_pagar) e a
mart_comum.dim_parceiro, mais os derivados (KPIs, flags de análise, geometria
dos gráficos via `relatorios/graficos.py`). O template `contas_a_pagar.html.j2`
consome o dict devolvido por `montar_contexto()` — nenhuma decisão visual aqui.

Semântica canônica (ver docs do DW) — perspectiva do lado PASSIVO:
- nota VENCIDA em aberto = tipo_documento='nf' AND status_parcela='aberto' AND
  dias_atraso>0 — NÓS estamos em atraso com o fornecedor;
- A VENCER = status_parcela='aberto' AND classe_titulo='divida' AND
  faixa_aging='a vencer' — desembolso futuro contratado;
- PAGA = tipo_documento='nf' AND status_parcela='fechado';
- "baixado" = PaidToDate da parcela (dinheiro + NC/adiantamento aplicados por
  reconciliação) — NUNCA o Paid;
- braço 'reconciliacao' das baixas = só encontros MANUAIS na conta do fornecedor
  (a reconciliação-espelho de sistema dobraria cada pagamento);
- valores da fato vêm ASSINADOS (crédito negativo) — o relatório exibe créditos
  como positivos;
- juros/desconto das baixas vêm de UDFs mortas na origem — encargos reais saem
  do razão (por isso não aparecem aqui).
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from core.db import execute_query
from relatorios import graficos
from relatorios.render import mes_br, moeda

# ── Constantes do relatório ───────────────────────────────────────────────────
GRUPOS_INTERCOMPANY = (111, 119)

# Tetos de linhas nas tabelas do HTML (proteção contra fornecedores gigantes,
# ex. intercompany com milhares de parcelas). Estouro vira aviso no relatório.
LIMITE_VENCIDAS = 500
LIMITE_DOSSIE_NFS = 40
LIMITE_PARCELAS_DOSSIE = 2000
LIMITE_PAGAS = 300
LIMITE_A_VENCER = 500
LIMITE_EVENTOS = 40
LIMITE_NCS = 50

# Ramp de aging (mesma paleta do contas a receber) + slate para "a vencer".
CORES_FAIXA = {
    "a vencer": "var(--ag0)",
    "1-30": "#E7B063",
    "31-60": "#C97F35",
    "61-90": "#A85A24",
    "91-180": "#86391D",
    "acima de 180": "#5E2015",
}
ORDEM_FAIXAS_VENCIDO = ["1-30", "31-60", "61-90", "91-180", "acima de 180"]

# Contrapartidas do braço reconciliação (fato_baixas_contas_a_pagar):
# quem abateu o título / o que consumiu o crédito.
CORES_CONTRAPARTIDA = [
    ("titulo", "var(--accent)"),
    ("credito de pagamento", "var(--ag0)"),
    ("nota de credito", "#C97F35"),
    ("adiantamento", "#86391D"),
    ("acerto", "#E7B063"),
]


# ── Normalização de linhas do banco ──────────────────────────────────────────
def _norm(v: Any) -> Any:
    """Decimal -> float (pyodbc devolve DECIMAL como Decimal; a geometria usa float)."""
    return float(v) if isinstance(v, Decimal) else v


def _linhas(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return [{k: _norm(v) for k, v in r.items()} for r in execute_query(sql, params)]


def _mes(d: Any) -> str:
    """date/'YYYY-MM-DD' -> 'YYYY-MM'."""
    if isinstance(d, (date, datetime)):
        return f"{d:%Y-%m}"
    return str(d)[:7]


def grupo_metodo(m: Optional[str]) -> str:
    """Normaliza o metodo_pagamento cru do SAP (OPCH.PymCode) em grupos legíveis.

    O campo mistura métodos ('transfbancaria', 'bol', 'caixa') com configurações
    por conta bancária ('pag-237-52188' = remessa banco 237 conta 52188) — o
    relatório agrupa; o código cru fica no tooltip/tabela quando importar.
    """
    if not m or not str(m).strip():
        return "sem método"
    m = str(m).strip().lower()
    if m.startswith("transf"):
        return "transferência"
    if m.startswith("bol"):
        return "boleto"
    if m.startswith("pag-"):
        return "pagamento bancário"
    if m == "caixa":
        return "caixa"
    if m.startswith("creditoforneced"):
        return "crédito de fornecedor"
    return m


def _agrupar_metodos(rows: List[Dict[str, Any]],
                     campo_valor: str = "saldo") -> List[Dict[str, Any]]:
    """Reduz linhas SQL agrupadas pelo metodo cru aos grupos de `grupo_metodo`."""
    acum: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        rotulo = grupo_metodo(r.get("metodo"))
        item = acum.setdefault(rotulo, {"metodo": rotulo, "qtd": 0, campo_valor: 0.0})
        item["qtd"] += int(r.get("qtd") or 0)
        item[campo_valor] += _f0(r.get(campo_valor))
    return sorted(acum.values(), key=lambda x: -x[campo_valor])


def filial_curta(nome: Optional[str]) -> str:
    """Encurta o nome jurídico das filiais recorrentes para caber em tabela."""
    if not nome:
        return "—"
    n = nome.lower()
    if "casa do montador" in n:
        return "Casa do Montador"
    if "supply chain" in n:
        return "Supply Chain"
    if n.startswith("dcs"):
        sufixo = n.rsplit("-", 1)[-1].strip() if "-" in n else ""
        return f"DCS ({sufixo.title()})" if sufixo else "DCS"
    return nome


def mascarar_documento(doc: Optional[str]) -> str:
    """CPF (PII) mascarado no meio; CNPJ (registro público) exibido inteiro."""
    if not doc:
        return "sem documento"
    digitos = "".join(c for c in doc if c.isdigit())
    if len(digitos) == 11:  # CPF
        return f"{digitos[:3]}.***.***-{digitos[9:]}"
    return doc


# ── Resolução de fornecedor (código exato ou nome LIKE) ──────────────────────
def resolver_fornecedores(entrada: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Resolve uma lista ('cod1, nome2, ...') em fornecedores da dim_parceiro.

    Retorna (resolvidos, pendencias): resolvido = match único (código exato
    vence); pendência = 0 ou 2+ candidatos (com a lista p/ o agente mostrar).
    """
    resolvidos: List[Dict[str, Any]] = []
    pendencias: List[Dict[str, Any]] = []
    termos = [t.strip() for t in (entrada or "").replace(";", ",").split(",") if t.strip()]
    for termo in termos:
        exato = _linhas(
            """
            SELECT codigo_parceiro, nome_parceiro, codigo_grupo, nome_grupo, cpf_cnpj_crd7
            FROM mart_comum.dim_parceiro
            WHERE tipo_parceiro = 'fornecedor' AND UPPER(codigo_parceiro) = UPPER(?)
            """,
            (termo,),
        )
        candidatos = exato or _linhas(
            """
            SELECT TOP 8 codigo_parceiro, nome_parceiro, codigo_grupo, nome_grupo, cpf_cnpj_crd7
            FROM mart_comum.dim_parceiro
            WHERE tipo_parceiro = 'fornecedor' AND nome_parceiro LIKE ?
            ORDER BY nome_parceiro
            """,
            (f"%{termo.lower()}%",),
        )
        if len(candidatos) == 1:
            c = candidatos[0]
            c["eh_intercompany"] = c.get("codigo_grupo") in GRUPOS_INTERCOMPANY
            resolvidos.append(c)
        else:
            pendencias.append({
                "termo": termo,
                "motivo": ("nenhum fornecedor encontrado" if not candidatos
                           else f"{len(candidatos)} candidatos — peça para escolher"),
                "candidatos": [
                    {"codigo_parceiro": c["codigo_parceiro"], "nome_parceiro": c["nome_parceiro"]}
                    for c in candidatos
                ],
            })
    return resolvidos, pendencias


# ── Queries por fornecedor ────────────────────────────────────────────────────
_FATO = "mart_financeiro.fato_contas_a_pagar"
_BAIXAS = "mart_financeiro.fato_baixas_contas_a_pagar"
_VENCIDA = "tipo_documento='nf' AND status_parcela='aberto' AND dias_atraso>0"
_A_VENCER = "status_parcela='aberto' AND classe_titulo='divida' AND faixa_aging='a vencer'"


def _q_aging(cod: str):
    return _linhas(f"""
        SELECT classe_titulo, faixa_aging, COUNT(*) AS qtd,
               COUNT(DISTINCT id_documento) AS qtd_docs, SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND status_parcela='aberto'
        GROUP BY classe_titulo, faixa_aging""", (cod,))


def _q_abertos_tipo(cod: str):
    return _linhas(f"""
        SELECT tipo_documento, classe_titulo, COUNT(*) AS qtd,
               SUM(valor_parcela) AS valor, SUM(valor_baixado) AS baixado,
               SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND status_parcela='aberto'
        GROUP BY tipo_documento, classe_titulo""", (cod,))


def _q_vencidas(cod: str):
    return _linhas(f"""
        SELECT TOP {LIMITE_VENCIDAS + 1}
               numero_documento, referencia_nf, numero_parcela, id_parcela, id_documento,
               data_emissao, data_vencimento, dias_atraso, faixa_aging,
               valor_parcela, valor_baixado, valor_baixado_dinheiro, saldo_aberto,
               metodo_pagamento, nome_filial, bloqueio_pagamento,
               teve_devolucao, suspeita_cancelamento
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}
        ORDER BY dias_atraso DESC, saldo_aberto DESC, id_parcela""", (cod,))


def _q_baixas_vencidas(cod: str):
    return _linhas(f"""
        SELECT id_parcela_baixada, origem_baixa, numero_origem, data_baixa,
               valor_aplicado, nome_banco_liquidado, contrapartida_encontro
        FROM {_BAIXAS} b
        WHERE b.codigo_parceiro=? AND b.id_parcela_baixada IN (
            SELECT id_parcela FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA})
        ORDER BY data_baixa""", (cod, cod))


def _q_creditos_abertos(cod: str):
    return _linhas(f"""
        SELECT id_parcela, tipo_documento, numero_documento, data_emissao,
               dias_atraso, valor_parcela, valor_baixado, saldo_aberto
        FROM {_FATO}
        WHERE codigo_parceiro=? AND status_parcela='aberto'
          AND classe_titulo='credito_fornecedor'
        ORDER BY ABS(saldo_aberto) DESC""", (cod,))


def _q_ncs(cod: str):
    lista = _linhas(f"""
        SELECT TOP {LIMITE_NCS}
               numero_documento, data_emissao, status_parcela, motivo_fechamento,
               data_fechamento, valor_parcela, saldo_aberto
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='credito'
        ORDER BY data_emissao DESC""", (cod,))
    agg = _linhas(f"""
        SELECT COUNT(DISTINCT numero_documento) AS qtd,
               COALESCE(SUM(ABS(valor_parcela)), 0) AS total
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='credito'""", (cod,))
    return lista, agg[0]


def _q_recon_ano(cod: str):
    return _linhas(f"""
        SELECT YEAR(data_baixa) AS ano, contrapartida_encontro,
               COUNT(*) AS qtd, SUM(valor_aplicado) AS valor
        FROM {_BAIXAS}
        WHERE codigo_parceiro=? AND origem_baixa='reconciliacao'
        GROUP BY YEAR(data_baixa), contrapartida_encontro
        ORDER BY ano, contrapartida_encontro""", (cod,))


def _q_eventos(cod: str):
    ultimos = _linhas(f"""
        SELECT TOP {LIMITE_EVENTOS}
               data_baixa, origem_baixa, numero_origem, numero_documento_baixado,
               tipo_documento_baixado, valor_aplicado, nome_banco_liquidado,
               contrapartida_encontro
        FROM {_BAIXAS} WHERE codigo_parceiro=?
        ORDER BY data_baixa DESC, numero_origem DESC""", (cod,))
    totais = _linhas(f"""
        SELECT origem_baixa, COUNT(*) AS qtd, SUM(valor_aplicado) AS valor
        FROM {_BAIXAS} WHERE codigo_parceiro=? GROUP BY origem_baixa""", (cod,))
    return ultimos, {t["origem_baixa"]: t for t in totais}


def _q_pagas(cod: str):
    lista = _linhas(f"""
        SELECT TOP {LIMITE_PAGAS}
               numero_documento, referencia_nf, numero_parcela, data_emissao,
               data_vencimento, data_fechamento,
               DATEDIFF(day, data_vencimento, data_fechamento) AS atraso_dias,
               valor_parcela, valor_baixado_dinheiro, motivo_fechamento,
               metodo_pagamento
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
          AND status_parcela='fechado'
        ORDER BY data_fechamento DESC, numero_documento DESC""", (cod,))
    agg = _linhas(f"""
        SELECT COUNT(*) AS qtd, COALESCE(SUM(valor_parcela), 0) AS valor,
               SUM(CASE WHEN data_fechamento IS NULL THEN 1 ELSE 0 END) AS sem_data
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
          AND status_parcela='fechado'""", (cod,))
    return lista, agg[0]


def _q_dist_atraso(cod: str):
    return _linhas(f"""
        SELECT CASE
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 0 THEN 'em dia'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 30 THEN '1-30'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 60 THEN '31-60'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 90 THEN '61-90'
                 ELSE 'acima de 90'
               END AS faixa,
               COUNT(*) AS qtd, SUM(valor_parcela) AS valor
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
          AND status_parcela='fechado' AND data_fechamento IS NOT NULL
        GROUP BY CASE
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 0 THEN 'em dia'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 30 THEN '1-30'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 60 THEN '31-60'
                 WHEN DATEDIFF(day, data_vencimento, data_fechamento) <= 90 THEN '61-90'
                 ELSE 'acima de 90'
               END""", (cod,))


def _q_comportamento(cod: str):
    return _linhas(f"""
        SELECT YEAR(data_fechamento) AS ano, COUNT(*) AS qtd,
               SUM(valor_parcela) AS valor,
               AVG(CAST(DATEDIFF(day, data_vencimento, data_fechamento) AS FLOAT)) AS atraso_medio,
               SUM(CASE WHEN data_fechamento > data_vencimento THEN 1 ELSE 0 END) AS qtd_atraso
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
          AND status_parcela='fechado' AND data_fechamento IS NOT NULL
        GROUP BY YEAR(data_fechamento) ORDER BY ano""", (cod,))


def _q_motivos(cod: str):
    return _linhas(f"""
        SELECT motivo_fechamento, COUNT(*) AS qtd, SUM(valor_baixado) AS valor
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
          AND status_parcela='fechado'
        GROUP BY motivo_fechamento ORDER BY SUM(valor_baixado) DESC""", (cod,))


def _q_fluxo(cod: str):
    emissoes = _linhas(f"""
        SELECT FORMAT(data_emissao, 'yyyy-MM') AS mes, SUM(valor_parcela) AS valor
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
        GROUP BY FORMAT(data_emissao, 'yyyy-MM')""", (cod,))
    baixas = _linhas(f"""
        SELECT FORMAT(data_baixa, 'yyyy-MM') AS mes, origem_baixa,
               SUM(valor_aplicado) AS valor
        FROM {_BAIXAS} WHERE codigo_parceiro=?
        GROUP BY FORMAT(data_baixa, 'yyyy-MM'), origem_baixa""", (cod,))
    return emissoes, baixas


def _q_a_vencer(cod: str):
    return _linhas(f"""
        SELECT TOP {LIMITE_A_VENCER + 1}
               numero_documento, referencia_nf, numero_parcela, id_documento,
               data_emissao, data_vencimento,
               DATEDIFF(day, CAST(GETDATE() AS date), data_vencimento) AS dias_ate_vencer,
               valor_parcela, valor_baixado, saldo_aberto, metodo_pagamento,
               bloqueio_pagamento
        FROM {_FATO} WHERE codigo_parceiro=? AND {_A_VENCER}
        ORDER BY data_vencimento, id_parcela""", (cod,))


# Agregados SEM TOP — os KPIs/manchetes NUNCA saem de uma lista truncada (uma
# parcela vencida a mais no fornecedor gigante não pode contradizer o total).
def _q_posicao_agg(cod: str):
    """Agregados cross-cutting da posição aberta (contam TODAS as parcelas)."""
    return _linhas(f"""
        SELECT COUNT(DISTINCT CASE WHEN tipo_documento='nf' AND classe_titulo='divida'
                                   THEN id_documento END) AS qtd_nfs,
               MAX(CASE WHEN classe_titulo='divida' AND dias_atraso>0 THEN dias_atraso END) AS dias_atraso_max,
               SUM(CASE WHEN suspeita_cancelamento='sim' THEN 1 ELSE 0 END) AS qtd_suspeitas,
               SUM(CASE WHEN bloqueio_pagamento='sim' THEN 1 ELSE 0 END) AS qtd_bloqueadas
        FROM {_FATO} WHERE codigo_parceiro=? AND status_parcela='aberto'""", (cod,))[0]


def _q_vencidas_agg(cod: str):
    """KPIs das NFs vencidas em aberto — sobre TODAS, não sobre o top-500."""
    agg = _linhas(f"""
        SELECT COUNT(*) AS qtd, COUNT(DISTINCT id_documento) AS qtd_nf,
               SUM(saldo_aberto) AS saldo,
               SUM(CAST(dias_atraso AS FLOAT) * saldo_aberto) AS soma_pond,
               SUM(CASE WHEN valor_baixado=0 THEN 1 ELSE 0 END) AS qtd_sem_baixa,
               SUM(CASE WHEN valor_baixado=0 THEN saldo_aberto ELSE 0 END) AS valor_sem_baixa,
               SUM(CASE WHEN valor_baixado>0 AND saldo_aberto<=1.0 THEN 1 ELSE 0 END) AS qtd_residuo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}""", (cod,))[0]
    por_metodo = _linhas(f"""
        SELECT metodo_pagamento AS metodo, COUNT(*) AS qtd, SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}
        GROUP BY metodo_pagamento ORDER BY SUM(saldo_aberto) DESC""", (cod,))
    por_mes = _linhas(f"""
        SELECT FORMAT(data_emissao, 'yyyy-MM') AS mes, COUNT(*) AS qtd, SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}
        GROUP BY FORMAT(data_emissao, 'yyyy-MM') ORDER BY mes""", (cod,))
    return agg, por_metodo, por_mes


def _q_a_vencer_agg(cod: str):
    """Resumo do a vencer — sobre TODAS as parcelas, não sobre o top-500."""
    agg = _linhas(f"""
        SELECT COUNT(*) AS qtd, COUNT(DISTINCT id_documento) AS qtd_nf,
               SUM(saldo_aberto) AS total,
               MIN(data_vencimento) AS primeiro, MAX(data_vencimento) AS ultimo,
               SUM(CASE WHEN data_vencimento <= DATEADD(day, 30, CAST(GETDATE() AS date))
                        THEN saldo_aberto ELSE 0 END) AS v30,
               SUM(CASE WHEN data_vencimento <= DATEADD(day, 60, CAST(GETDATE() AS date))
                        THEN saldo_aberto ELSE 0 END) AS v60
        FROM {_FATO} WHERE codigo_parceiro=? AND {_A_VENCER}""", (cod,))[0]
    cronograma = _linhas(f"""
        SELECT FORMAT(data_vencimento, 'yyyy-MM') AS mes, COUNT(*) AS qtd, SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_A_VENCER}
        GROUP BY FORMAT(data_vencimento, 'yyyy-MM') ORDER BY mes""", (cod,))
    por_metodo = _linhas(f"""
        SELECT metodo_pagamento AS metodo, COUNT(*) AS qtd, SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_A_VENCER}
        GROUP BY metodo_pagamento ORDER BY SUM(saldo_aberto) DESC""", (cod,))
    # Soma de todos os títulos do próximo vencimento, inclusive os fora da lista paginada.
    prox = _linhas(f"""
        SELECT TOP 1 SUM(saldo_aberto) AS saldo_aberto FROM {_FATO}
        WHERE codigo_parceiro=? AND {_A_VENCER}
        GROUP BY data_vencimento ORDER BY data_vencimento""", (cod,))
    return agg, cronograma, por_metodo, (_f0(prox[0]["saldo_aberto"]) if prox else None)


def _q_ids_dossie(cod: str):
    """IDs das NFs vencidas com MAIOR atraso (limita o dossiê SEM cortar NF no meio)."""
    rows = _linhas(f"""
        SELECT TOP {LIMITE_DOSSIE_NFS} id_documento, MAX(dias_atraso) AS max_atraso,
               SUM(saldo_aberto) AS saldo
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}
        GROUP BY id_documento ORDER BY MAX(dias_atraso) DESC, SUM(saldo_aberto) DESC""", (cod,))
    total = _linhas(f"""
        SELECT COUNT(DISTINCT id_documento) AS n
        FROM {_FATO} WHERE codigo_parceiro=? AND {_VENCIDA}""", (cod,))[0]["n"]
    return [r["id_documento"] for r in rows], int(total)


def _q_docs_por_ids(cod: str, ids: List[str]):
    """Todas as parcelas (qualquer status) das NFs do dossiê — IN (…) sem cortar NF."""
    if not ids:
        return []
    marcadores = ",".join("?" for _ in ids)
    return _linhas(f"""
        SELECT numero_documento, referencia_nf, numero_parcela, id_parcela, id_documento,
               data_emissao, data_vencimento, dias_atraso, faixa_aging,
               valor_parcela, valor_baixado, saldo_aberto, metodo_pagamento,
               status_parcela, motivo_fechamento, data_fechamento, bloqueio_pagamento
        FROM {_FATO} WHERE codigo_parceiro=? AND id_documento IN ({marcadores})
        ORDER BY id_documento, numero_parcela""", (cod, *ids))


def _q_risco(cod: str):
    return _linhas(f"""
        SELECT periodo, qtd, valor,
               qtd_atraso, valor_atraso, qtd_atraso_30, valor_atraso_30
        FROM (
          SELECT 'historico' AS periodo, COUNT(*) AS qtd, SUM(valor_parcela) AS valor,
                 SUM(CASE WHEN data_fechamento > data_vencimento THEN 1 ELSE 0 END) AS qtd_atraso,
                 SUM(CASE WHEN data_fechamento > data_vencimento THEN valor_parcela ELSE 0 END) AS valor_atraso,
                 SUM(CASE WHEN DATEDIFF(day, data_vencimento, data_fechamento) > 30 THEN 1 ELSE 0 END) AS qtd_atraso_30,
                 SUM(CASE WHEN DATEDIFF(day, data_vencimento, data_fechamento) > 30 THEN valor_parcela ELSE 0 END) AS valor_atraso_30
          FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf' AND status_parcela='fechado'
          UNION ALL
          SELECT 'ultimos_24m', COUNT(*), SUM(valor_parcela),
                 SUM(CASE WHEN data_fechamento > data_vencimento THEN 1 ELSE 0 END),
                 SUM(CASE WHEN data_fechamento > data_vencimento THEN valor_parcela ELSE 0 END),
                 SUM(CASE WHEN DATEDIFF(day, data_vencimento, data_fechamento) > 30 THEN 1 ELSE 0 END),
                 SUM(CASE WHEN DATEDIFF(day, data_vencimento, data_fechamento) > 30 THEN valor_parcela ELSE 0 END)
          FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf' AND status_parcela='fechado'
            AND data_fechamento >= DATEADD(month, -24, CAST(GETDATE() AS date))
        ) x""", (cod, cod))


def _q_perfil(cod: str):
    linhas = _linhas(f"""
        SELECT MIN(data_emissao) AS primeira_emissao, MAX(data_emissao) AS ultima_emissao,
               COUNT(DISTINCT id_documento) AS qtd_nf, SUM(valor_parcela) AS valor_total,
               AVG(CAST(DATEDIFF(day, data_emissao, data_vencimento) AS FLOAT)) AS prazo_medio
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'""", (cod,))
    return linhas[0]


def _q_filiais(cod: str):
    return _linhas(f"""
        SELECT TOP 5 nome_filial, COUNT(*) AS qtd
        FROM {_FATO} WHERE codigo_parceiro=? AND tipo_documento='nf'
        GROUP BY nome_filial ORDER BY COUNT(*) DESC""", (cod,))


def _q_contexto_carteira(cod: str):
    """Peso do fornecedor na carteira de fornecedores de MERCADO (sem intercompany)
    + ranking por dívida bruta aberta. Não há wide de fornecedores — os agregados
    saem da própria fato (posição aberta, algumas dezenas de milhares de linhas)."""
    fato = _linhas(f"""
        SELECT SUM(CASE WHEN classe_titulo='divida' AND dias_atraso>0 THEN saldo_aberto ELSE 0 END) AS carteira_vencido,
               SUM(CASE WHEN classe_titulo='divida' AND faixa_aging='a vencer' THEN saldo_aberto ELSE 0 END) AS carteira_a_vencer,
               SUM(CASE WHEN codigo_parceiro=? AND classe_titulo='divida' AND dias_atraso>0 THEN saldo_aberto ELSE 0 END) AS fornecedor_vencido,
               SUM(CASE WHEN codigo_parceiro=? AND classe_titulo='divida' AND faixa_aging='a vencer' THEN saldo_aberto ELSE 0 END) AS fornecedor_a_vencer
        FROM {_FATO} WHERE status_parcela='aberto' AND eh_intercompany='nao'""",
        (cod, cod))
    rank = _linhas(f"""
        SELECT COUNT(*) + 1 AS rank_devido
        FROM (SELECT codigo_parceiro, SUM(saldo_aberto) AS total_divida
              FROM {_FATO}
              WHERE status_parcela='aberto' AND eh_intercompany='nao'
                AND classe_titulo='divida'
              GROUP BY codigo_parceiro) x
        WHERE x.total_divida > (SELECT COALESCE(SUM(saldo_aberto), 0) FROM {_FATO}
                                WHERE codigo_parceiro=? AND status_parcela='aberto'
                                  AND classe_titulo='divida')""", (cod,))
    return fato[0], (rank[0]["rank_devido"] if rank else None)


# ── Derivados ────────────────────────────────────────────────────────────────
def _f0(v: Any) -> float:
    return float(v) if v is not None else 0.0


def _posicao(aging: List[Dict], creditos_abertos: List[Dict],
             abertos_tipo: List[Dict], pos_agg: Dict[str, Any],
             av_agg: Dict[str, Any], valor_proxima: Optional[float]) -> Dict[str, Any]:
    """Posição-manchete do fornecedor. Totais vêm do aging (GROUP BY completo) e
    os agregados de contagem/atraso das queries `pos_agg`/`av_agg` — nada de
    lista truncada, para o topo nunca contradizer as tabelas."""
    divida = [r for r in aging if r["classe_titulo"] == "divida"]
    faixas = {r["faixa_aging"]: r for r in divida}
    total_devido = sum(_f0(r["saldo"]) for r in divida)
    total_a_vencer = _f0(faixas.get("a vencer", {}).get("saldo"))
    total_vencido = total_devido - total_a_vencer
    creditos = -sum(_f0(r["saldo"]) for r in aging if r["classe_titulo"] == "credito_fornecedor")
    por_tipo = {r["tipo_documento"]: r for r in abertos_tipo
                if r["classe_titulo"] == "credito_fornecedor"}
    credito_nc = -_f0(por_tipo.get("credito", {}).get("saldo"))
    credito_pagamento = -_f0(por_tipo.get("pagamento_nao_aplicado", {}).get("saldo"))
    # dívida provisória: drafts não postados (fora do razão) — quase sempre zero
    pre = next((r for r in abertos_tipo
                if r["tipo_documento"] == "pre_lancamento"
                and r["classe_titulo"] == "divida"), {})
    return {
        "total_devido": total_devido,
        "total_vencido": total_vencido,
        "total_a_vencer": total_a_vencer,
        "total_creditos": creditos,
        "saldo_liquido": total_devido - creditos,
        "qtd_parcelas_abertas": sum(int(r["qtd"]) for r in divida),
        "qtd_nfs_abertas": int(pos_agg.get("qtd_nfs") or 0),
        "dias_atraso_max": int(pos_agg.get("dias_atraso_max") or 0),
        "faixas_vencido": {f: _f0(faixas.get(f, {}).get("saldo")) for f in ORDEM_FAIXAS_VENCIDO},
        "qtd_por_faixa": {f: int(faixas.get(f, {}).get("qtd") or 0)
                          for f in ["a vencer"] + ORDEM_FAIXAS_VENCIDO},
        "credito_nc": credito_nc,
        "credito_pagamento": credito_pagamento,
        "credito_razao": max(creditos - credito_nc - credito_pagamento, 0.0),
        "idade_credito_max": max((int(r["dias_atraso"] or 0) for r in creditos_abertos), default=0),
        "credito_cobre_vencido": creditos >= total_vencido > 0,
        "proxima_parcela_em": av_agg.get("primeiro"),
        "valor_proxima_parcela": valor_proxima,
        "qtd_suspeitas": int(pos_agg.get("qtd_suspeitas") or 0),
        "qtd_bloqueadas": int(pos_agg.get("qtd_bloqueadas") or 0),
        "pre_lancamento_qtd": int(pre.get("qtd") or 0),
        "pre_lancamento_valor": _f0(pre.get("saldo")),
    }


def _strip(posicao: Dict[str, Any]) -> List[Dict[str, Any]]:
    total = posicao["total_devido"]
    if total <= 0:
        return []
    fatias = []
    itens = [("a vencer", posicao["total_a_vencer"])] + \
            [(f, posicao["faixas_vencido"][f]) for f in ORDEM_FAIXAS_VENCIDO]
    for faixa, valor in itens:
        if valor <= 0:
            continue
        fatias.append({
            "faixa": faixa, "valor": valor, "cor": CORES_FAIXA[faixa],
            "pct": round(valor / total * 100, 2),
            "qtd": posicao["qtd_por_faixa"].get(faixa, 0),
        })
    return fatias


def _dossie(docs: List[Dict], baixas_venc: List[Dict], ids_ordenados: List[str],
            total_nfs: int) -> Tuple[List[Dict], int]:
    """Monta o dossiê a partir das parcelas das NFs já escolhidas (top-atraso por
    query) — `ids_ordenados` fixa a ordem; nenhuma NF é cortada no meio."""
    baixas_por_parcela: Dict[str, List[Dict]] = {}
    for b in baixas_venc:
        baixas_por_parcela.setdefault(b["id_parcela_baixada"], []).append(b)
    por_nf: Dict[str, List[Dict]] = {}
    for p in docs:
        por_nf.setdefault(p["id_documento"], []).append(p)
    nfs = []
    for id_doc in ids_ordenados:
        parcelas = por_nf.get(id_doc)
        if not parcelas:
            continue
        parcelas.sort(key=lambda p: int(p["numero_parcela"] or 0))
        vencidas = [p for p in parcelas
                    if p["status_parcela"] == "aberto" and _f0(p["dias_atraso"]) > 0]
        if not vencidas:
            continue
        max_atraso = max(int(p["dias_atraso"]) for p in vencidas)
        cor_faixa = next((p["faixa_aging"] for p in vencidas
                          if int(p["dias_atraso"]) == max_atraso), None)
        baixas_nf = []
        for p in vencidas:
            for b in baixas_por_parcela.get(p["id_parcela"], []):
                baixas_nf.append({**b, "numero_parcela": p["numero_parcela"],
                                  "residuo": _f0(p["saldo_aberto"])})
        nfs.append({
            "numero_documento": parcelas[0]["numero_documento"],
            "referencia_nf": parcelas[0].get("referencia_nf"),
            "data_emissao": parcelas[0]["data_emissao"],
            "metodo": grupo_metodo(parcelas[0]["metodo_pagamento"]),
            "qtd_parcelas": len(parcelas),
            "qtd_vencidas": len(vencidas),
            "saldo_vencido": sum(_f0(p["saldo_aberto"]) for p in vencidas),
            "max_atraso": max_atraso,
            "cor_max": CORES_FAIXA.get(cor_faixa or "", "var(--ag0)"),
            "tem_bloqueio": any(p.get("bloqueio_pagamento") == "sim" for p in parcelas),
            "parcelas": parcelas,
            "baixas": baixas_nf,
        })
    return nfs, total_nfs


def _kpis_vencidas(agg: Dict[str, Any], por_metodo: List[Dict],
                   por_mes: List[Dict]) -> Optional[Dict[str, Any]]:
    """KPIs das vencidas montados sobre os AGREGADOS SQL (não sobre a lista)."""
    qtd = int(agg.get("qtd") or 0)
    if qtd == 0:
        return None
    saldo = _f0(agg.get("saldo"))
    return {
        "saldo": saldo,
        "qtd": qtd,
        "qtd_nf": int(agg.get("qtd_nf") or 0),
        "atraso_ponderado": (_f0(agg.get("soma_pond")) / saldo) if saldo else 0.0,
        "qtd_sem_baixa": int(agg.get("qtd_sem_baixa") or 0),
        "valor_sem_baixa": _f0(agg.get("valor_sem_baixa")),
        "qtd_residuo": int(agg.get("qtd_residuo") or 0),
        "por_metodo": _agrupar_metodos(por_metodo),
        "por_mes_emissao": [{"mes": r["mes"], "qtd": int(r["qtd"]), "saldo": _f0(r["saldo"])}
                            for r in por_mes],
    }


def _resumo_a_vencer(agg: Dict[str, Any], cronograma: List[Dict],
                     por_metodo: List[Dict]) -> Optional[Dict[str, Any]]:
    """Resumo do a vencer montado sobre os AGREGADOS SQL (não sobre a lista)."""
    if int(agg.get("qtd") or 0) == 0:
        return None
    total = _f0(agg.get("total"))
    v30, v60 = _f0(agg.get("v30")), _f0(agg.get("v60"))
    return {
        "total": total,
        "qtd": int(agg.get("qtd") or 0),
        "qtd_nf": int(agg.get("qtd_nf") or 0),
        "primeiro": agg.get("primeiro"),
        "ultimo": agg.get("ultimo"),
        "v30": v30, "v60": v60,
        "pct30": v30 / total * 100 if total else 0.0,
        "pct60": v60 / total * 100 if total else 0.0,
        "cronograma": [{"mes": r["mes"], "qtd": int(r["qtd"]), "saldo": _f0(r["saldo"])}
                       for r in cronograma],
        "por_metodo": _agrupar_metodos(por_metodo),
    }


def _meses_continuos(*dicionarios: Dict[str, float]) -> List[str]:
    chaves = sorted(set().union(*[set(d) for d in dicionarios if d]))
    if not chaves:
        return []
    a, m = int(chaves[0][:4]), int(chaves[0][5:7])
    fim_a, fim_m = int(chaves[-1][:4]), int(chaves[-1][5:7])
    meses = []
    while (a, m) <= (fim_a, fim_m):
        meses.append(f"{a}-{m:02d}")
        m += 1
        if m == 13:
            a, m = a + 1, 1
    return meses


# ── Contexto completo ────────────────────────────────────────────────────────
def montar_contexto(codigo: str) -> Dict[str, Any]:
    """Executa todas as queries do relatório para `codigo` e devolve o contexto
    pronto para `render.renderizar('contas_a_pagar.html.j2', contexto)`."""
    cod = codigo.strip()

    cadastro_rows = _linhas(
        """SELECT codigo_parceiro, nome_parceiro, codigo_grupo, nome_grupo, cpf_cnpj_crd7
           FROM mart_comum.dim_parceiro WHERE UPPER(codigo_parceiro) = UPPER(?)""", (cod,))
    if not cadastro_rows:
        raise ValueError(f"Fornecedor '{cod}' não encontrado na dim_parceiro.")
    cadastro = cadastro_rows[0]
    cod = cadastro["codigo_parceiro"]

    eh_ic = cadastro.get("codigo_grupo") in GRUPOS_INTERCOMPANY

    aging = _q_aging(cod)
    abertos_tipo = _q_abertos_tipo(cod)
    pos_agg = _q_posicao_agg(cod)
    venc_agg, venc_por_metodo, venc_por_mes = _q_vencidas_agg(cod)
    av_agg, av_cronograma, av_por_metodo, av_valor_proxima = _q_a_vencer_agg(cod)
    vencidas = _q_vencidas(cod)
    vencidas_truncado = len(vencidas) > LIMITE_VENCIDAS
    vencidas = vencidas[:LIMITE_VENCIDAS]
    ids_dossie, dossie_total = _q_ids_dossie(cod)
    docs_dossie = _q_docs_por_ids(cod, ids_dossie)
    baixas_venc = _q_baixas_vencidas(cod)
    creditos_abertos = _q_creditos_abertos(cod)
    ncs, ncs_agg = _q_ncs(cod)
    recon_ano = _q_recon_ano(cod)
    eventos, eventos_totais = _q_eventos(cod)
    pagas, pagas_agg = _q_pagas(cod)
    dist = _q_dist_atraso(cod)
    comportamento = _q_comportamento(cod)
    motivos = _q_motivos(cod)
    fluxo_emissoes, fluxo_baixas = _q_fluxo(cod)
    a_vencer = _q_a_vencer(cod)
    a_vencer_truncado = len(a_vencer) > LIMITE_A_VENCER
    a_vencer = a_vencer[:LIMITE_A_VENCER]
    risco_rows = _q_risco(cod)
    perfil = _q_perfil(cod)
    filiais = _q_filiais(cod)
    # Contexto de carteira só faz sentido para fornecedor DE MERCADO (a carteira
    # de comparação exclui intercompany — um IC não está no denominador nem no rank).
    if eh_ic:
        ctx_carteira, rank_devido = {"carteira_vencido": 0.0, "carteira_a_vencer": 0.0}, None
    else:
        ctx_carteira, rank_devido = _q_contexto_carteira(cod)

    posicao = _posicao(aging, creditos_abertos, abertos_tipo, pos_agg, av_agg, av_valor_proxima)
    kpis_venc = _kpis_vencidas(venc_agg, venc_por_metodo, venc_por_mes)
    dossie, dossie_total = _dossie(docs_dossie, baixas_venc, ids_dossie, dossie_total)
    resumo_av = _resumo_a_vencer(av_agg, av_cronograma, av_por_metodo)
    # vencido que NÃO é NF (adiantamento/razão credor) — a seção 2 só lista NFs
    vencido_nf = kpis_venc["saldo"] if kpis_venc else 0.0
    vencido_nao_nf = max(posicao["total_vencido"] - vencido_nf, 0.0)

    # enriquecimento de exibição
    for p in vencidas:
        p["metodo_rotulo"] = grupo_metodo(p["metodo_pagamento"])
        p["filial_rotulo"] = filial_curta(p["nome_filial"])
        p["cor_faixa"] = CORES_FAIXA.get(p["faixa_aging"], "var(--ag0)")
    for nf in dossie:
        for p in nf["parcelas"]:
            p["cor_faixa"] = CORES_FAIXA.get(p["faixa_aging"] or "", "var(--ag0)")
    for e in eventos:
        e["origem_rotulo"] = "pagamento" if e["origem_baixa"] == "pagamento" else "reconciliação"
    for r in pagas:
        r["metodo_rotulo"] = grupo_metodo(r["metodo_pagamento"])
    for p in a_vencer:
        p["metodo_rotulo"] = grupo_metodo(p["metodo_pagamento"])

    # pagas / comportamento
    dist_ordenada = sorted(
        dist, key=lambda r: ["em dia", "1-30", "31-60", "61-90", "acima de 90"].index(r["faixa"]))
    valor_pagas = _f0(pagas_agg["valor"])
    em_dia_valor = next((_f0(r["valor"]) for r in dist_ordenada if r["faixa"] == "em dia"), 0.0)
    risco = {r["periodo"]: r for r in risco_rows}
    for r in risco.values():
        base_q, base_v = _f0(r["qtd"]), _f0(r["valor"])
        r["pct_qtd_atraso"] = _f0(r["qtd_atraso"]) / base_q * 100 if base_q else 0.0
        r["pct_valor_atraso"] = _f0(r["valor_atraso"]) / base_v * 100 if base_v else 0.0
        r["pct_qtd_atraso_30"] = _f0(r["qtd_atraso_30"]) / base_q * 100 if base_q else 0.0
        r["pct_valor_atraso_30"] = _f0(r["valor_atraso_30"]) / base_v * 100 if base_v else 0.0

    # reconciliações
    anos_recon = sorted({int(r["ano"]) for r in recon_ano})
    dados_recon = {(int(r["ano"]), r["contrapartida_encontro"]): _f0(r["valor"])
                   for r in recon_ano}
    cats_recon = [(c, cor) for c, cor in CORES_CONTRAPARTIDA
                  if any(r["contrapartida_encontro"] == c for r in recon_ano)]

    # fluxo mensal
    d_emis = {r["mes"]: _f0(r["valor"]) for r in fluxo_emissoes}
    d_pag = {r["mes"]: _f0(r["valor"]) for r in fluxo_baixas
             if r["origem_baixa"] == "pagamento"}
    d_recon = {r["mes"]: _f0(r["valor"]) for r in fluxo_baixas
               if r["origem_baixa"] == "reconciliacao"}
    meses = _meses_continuos(d_emis, d_pag, d_recon)
    series_fluxo = [("Emissões de NF de entrada", "var(--accent)", d_emis),
                    ("Pagamentos (dinheiro)", "var(--ag0)", d_pag),
                    ("Reconciliações manuais", "#C97F35", d_recon)]

    # tendência (últimos 2 anos com fechamento)
    tendencia = None
    if len(comportamento) >= 2:
        antes, agora = comportamento[-2], comportamento[-1]
        delta = _f0(agora["atraso_medio"]) - _f0(antes["atraso_medio"])
        if abs(delta) >= 3:
            tendencia = {"direcao": "piorando" if delta > 0 else "melhorando",
                         "de": _f0(antes["atraso_medio"]), "para": _f0(agora["atraso_medio"]),
                         "ano_de": int(antes["ano"]), "ano_para": int(agora["ano"])}

    total_devido = posicao["total_devido"]
    flags = {
        "tem_vencido": posicao["total_vencido"] > 0.005,
        "tem_a_vencer": posicao["total_a_vencer"] > 0.005,
        "tem_pagas": int(pagas_agg["qtd"]) > 0,
        "tem_creditos": posicao["total_creditos"] > 0.005,
        "pct_vencido": posicao["total_vencido"] / total_devido * 100 if total_devido else 0.0,
        "pct_a_vencer": posicao["total_a_vencer"] / total_devido * 100 if total_devido else 0.0,
        "nada_acima_90": (posicao["faixas_vencido"]["91-180"] <= 0
                          and posicao["faixas_vencido"]["acima de 180"] <= 0),
        "tendencia": tendencia,
        "compra_recente_dias": ((date.today() - perfil["ultima_emissao"]).days
                                if perfil.get("ultima_emissao") else None),
        "risco_baixo": (_f0(risco.get("historico", {}).get("pct_valor_atraso_30"))) < 5.0,
        "eh_intercompany": eh_ic,
        "vencido_nao_nf": vencido_nao_nf if vencido_nao_nf > 0.01 else 0.0,
    }

    graf = {
        "aging": graficos.barras_h(
            [(f, posicao["total_a_vencer"] if f == "a vencer" else posicao["faixas_vencido"][f],
              f"{f}: {moeda(posicao['total_a_vencer'] if f == 'a vencer' else posicao['faixas_vencido'][f])} "
              f"em {posicao['qtd_por_faixa'].get(f, 0)} parcela(s)")
             for f in ["a vencer"] + ORDEM_FAIXAS_VENCIDO],
            cores=[CORES_FAIXA[f] for f in ["a vencer"] + ORDEM_FAIXAS_VENCIDO],
        ) if total_devido > 0 else None,
        "venc_emissao": graficos.colunas(
            [(mes_br(r["mes"]), r["saldo"], f"{r['qtd']} parcelas")
             for r in kpis_venc["por_mes_emissao"]], largura=430, altura=200,
        ) if kpis_venc else None,
        "fluxo": graficos.linhas_temporais(meses, series_fluxo) if meses else None,
        "atraso_ano": graficos.divergentes(
            [(str(int(r["ano"])), _f0(r["atraso_medio"])) for r in comportamento],
            rotulo_neg="pagamos adiantado", rotulo_pos="pagamos com atraso"),
        "dist": graficos.barras_h(
            [(r["faixa"], float(r["qtd"]),
              f"{int(r['qtd'])} parcelas ({moeda(_f0(r['valor']))})")
             for r in dist_ordenada], fmt="num"),
        "motivos": graficos.barras_h(
            [(r["motivo_fechamento"] or "sem motivo", _f0(r["valor"]),
              f"{moeda(_f0(r['valor']))} em {int(r['qtd'])} parcelas")
             for r in motivos]),
        "recon": graficos.empilhadas(anos_recon, cats_recon, dados_recon),
        "av_cron": graficos.colunas(
            [(mes_br(r["mes"]), r["saldo"], f"{int(r['qtd'])} parc.")
             for r in resumo_av["cronograma"]], largura=460, altura=210, cor="var(--ag0)",
        ) if resumo_av else None,
    }

    carteira_vencido = _f0(ctx_carteira["carteira_vencido"])
    carteira_a_vencer = _f0(ctx_carteira["carteira_a_vencer"])

    return {
        "fornecedor": {
            "codigo": cod,
            "nome": cadastro["nome_parceiro"],
            "grupo": cadastro.get("nome_grupo") or "—",
            "documento": mascarar_documento(cadastro.get("cpf_cnpj_crd7")),
            "filiais": [{"filial": filial_curta(r["nome_filial"]), "qtd": int(r["qtd"])}
                        for r in filiais],
        },
        "posicao": posicao,
        "strip": _strip(posicao),
        "contexto_carteira": {
            "carteira_vencido": carteira_vencido,
            "carteira_a_vencer": carteira_a_vencer,
            "part_vencido_pct": (posicao["total_vencido"] / carteira_vencido * 100
                                 if carteira_vencido else 0.0),
            "part_a_vencer_pct": (posicao["total_a_vencer"] / carteira_a_vencer * 100
                                  if carteira_a_vencer else 0.0),
            "rank_devido": rank_devido,
        },
        "vencidas": {"linhas": vencidas, "truncado": vencidas_truncado, "kpis": kpis_venc},
        "dossie": {"nfs": dossie, "qtd_total": dossie_total,
                   "truncado": dossie_total > len(dossie)},
        "creditos": {"abertos": creditos_abertos, "ncs": ncs,
                     "ncs_qtd": int(ncs_agg["qtd"]), "ncs_total": _f0(ncs_agg["total"])},
        "recon": {"linhas": recon_ano,
                  "total_qtd": sum(int(r["qtd"]) for r in recon_ano),
                  "total_valor": sum(_f0(r["valor"]) for r in recon_ano),
                  "legenda": cats_recon},
        "eventos": {"linhas": eventos,
                    "pag": eventos_totais.get("pagamento", {"qtd": 0, "valor": 0.0}),
                    "recon": eventos_totais.get("reconciliacao", {"qtd": 0, "valor": 0.0})},
        "pagas": {"linhas": pagas, "qtd": int(pagas_agg["qtd"]), "valor": valor_pagas,
                  "sem_data": int(pagas_agg["sem_data"] or 0),
                  "dist": dist_ordenada, "comportamento": comportamento,
                  "pct_em_dia_valor": em_dia_valor / valor_pagas * 100 if valor_pagas else 0.0,
                  "truncado": int(pagas_agg["qtd"]) > len(pagas)},
        "risco": risco,
        "perfil": {**perfil,
                   "ticket_nf": (_f0(perfil["valor_total"]) / int(perfil["qtd_nf"])
                                 if perfil.get("qtd_nf") else 0.0)},
        "a_vencer": {"linhas": a_vencer, "resumo": resumo_av, "truncado": a_vencer_truncado},
        "graficos": graf,
        "legenda_fluxo": [(n, c) for n, c, _ in series_fluxo],
        "cores_faixa": CORES_FAIXA,
        "flags": flags,
        "posicao_de": date.today(),
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }
