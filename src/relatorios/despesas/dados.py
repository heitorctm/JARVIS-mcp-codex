#!/usr/bin/env python3
"""Camada de DADOS do relatório de despesas por loja — queries + contexto.

Toda a informação do relatório sai daqui: queries parametrizadas (`?`) sobre a
mart_financeiro.wide_despesas (braço 'nota' — despesa COM documento fiscal) e a
mart_comum.dim_loja. Tudo em mart_* — a tool não lê schema int (GRANT por
SCHEMA sobrevive ao rebuild do dbt). O template `despesas.html.j2` consome o
dict devolvido por `montar_contexto()` — nenhuma decisão visual mora aqui.

Semântica canônica (ver schema.yml da wide_despesas / MANUAL_wide_despesas.md):
- SÓ o braço tipo_registro='nota' entra: o relatório é DE LOJA, e loja só
  existe na despesa com NF (U_Loja do documento). O braço 'sem_nota' (juros,
  tarifas, lançamento manual do razão) não tem loja por natureza — fica FORA,
  e o relatório diz isso com todas as letras (nota de escopo);
- a wide JÁ ENTRA FILTRADA a despesa (tipo_nota='servico' OU conta de natureza
  'despesa') — não há filtro de despesa a reaplicar aqui;
- `valor` é a métrica somável, com sinal já aplicado (devolução/'credito'
  abate); a data é a do documento (TaxDate), a mesma da DRE por loja;
- `categoria_despesa` separa o TIPO do gasto (operacional/pessoal/financeira/
  tributaria/outras); "gasto operacional de loja" = categoria='operacional';
- intercompany é FLAG, nunca filtro (padrão do DW) — o relatório mostra o
  recorte, mas não exclui nada;
- centro de custo (CC) e compra ordem (CO) por linha estão em RAMPA de
  adoção (desde ago/2026) — a seção se auto-dimensiona ao preenchimento real
  do período. Só contam códigos da lista fechada do negócio (fora dela a wide
  já traz NULL), e uma CO pode aparecer em mais de um CC.

PREVISTO × REALIZADO do MÊS DO RELATÓRIO (decisão do usuário, 17/08/2026 —
substitui a "previsão do próximo mês" com mediana):
- o previsto é do PRÓPRIO mês pedido, nunca do seguinte: a base de 3 meses
  fechados prevê o mês imediatamente após ela. Prever o mês seguinte exigiria
  o mês do relatório já fechado — a partir da mesma base seria extrapolar 2
  meses e rotular como 1;
- PREVISTO = MÉDIA MÓVEL dos 3 meses fechados anteriores (a mesma régua do KPI
  do topo), aberta em RECORRENTE (par fornecedor×conta presente nos 3 meses →
  média dos 3) + VARIÁVEL (o resto → média). Como as duas metades usam média,
  recorrente + variável = média móvel do total por construção: a decomposição
  informa ONDE o gasto é previsível, não altera o número. O total VARIÁVEL sai
  por RESÍDUO (total − recorrente, o que garante o fechamento), mas acompanha a
  lista dos pares que o compõem — inclusive os que ESTREIAM no mês, sem nenhum
  mês-base (flag `novo`); o resto da cauda vai por subtração, para a coluna do
  drill fechar com a linha "+ variável";
- REALIZADO = o que veio no mesmo par no mês do relatório. Mês corrente ⇒
  parcial (até a data de corte do DW), e o par sem lançamento sai como "—"
  — a tabela é um checklist do que falta lançar. Mês fechado ⇒ backtest;
- modo INTERVALO não tem "mês do relatório" (janela quebrada no meio do mês):
  a seção inteira some.
Medido em ago/2026: 51-80% da despesa de uma loja é recorrente.

COMPROMISSOS DO MÊS SEGUINTE (17/08/2026) — só quando o mês do relatório ainda
está ABERTO. NÃO é uma segunda previsão: é a lista do que já está contratado
(as mesmas recorrentes, pelo valor típico) + a faixa do que costuma vir de
variável, dizendo que a previsão fechada sai quando o mês corrente fechar.
Desenho escolhido depois de MEDIR, em 17 lojas / 250 previsões um mês à frente,
que nenhum método bate a média móvel de 3 meses e que todos erram muito o total
de um mês: MM3 26,5% · último valor 25,6% (maduras) · quadrática 28,8% ·
MM6 28,2% · MM12/ano 37,8% · regressão linear 33,2%. R² alto (0,76-0,83 nas
maduras) NÃO significa boa previsão — a curva captura o crescimento 2024→2026 e
extrapolá-la um mês à frente é pior que acompanhar o nível atual. Conclusão: o
ponto não é melhorável, então o valor está em separar COMPROMISSO de APOSTA.

O mesmo par (fornecedor × conta) que define recorrente × variável alimenta o
EMPILHADO da evolução mensal (fixo × variável por mês, com a % dentro da faixa)
— uma query só, em `_montar_pares`.
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from core.db import execute_query
from relatorios import graficos
from relatorios.render import mes_br, moeda

# ── Constantes do relatório ───────────────────────────────────────────────────
# Piso de dados: antes de 2024 a loja (U_Loja) quase não era preenchida na NF
# de compra — um relatório de 2023 sairia vazio/enganoso.
PISO_DADOS = date(2024, 1, 1)

# Tetos de exibição (KPIs e composições NUNCA saem de lista truncada).
# O teto do detalhe é em DOCUMENTOS, escolhidos por materialidade em agregado
# SQL — documento nunca é cortado no meio (as linhas vêm só dos docs do teto).
LIMITE_DOCS_DETALHE = 300        # documentos detalhados por loja
LIMITE_RECORRENTES_EXIBIDAS = 15
LIMITE_VARIAVEIS_EXIBIDAS = 25   # cauda das não-recorrentes (drill "o que é variável")
LIMITE_CONTAS_EXIBIDAS = 20
LIMITE_FORNECEDORES_EXIBIDOS = 12
MESES_EVOLUCAO = 13              # janela do gráfico de evolução mensal
# Projeção de fechamento só com um mínimo de dias decorridos (senão é ruído).
MIN_DIAS_PROJECAO = 5

ORDEM_CATEGORIAS = ["operacional", "pessoal", "financeira", "tributaria",
                    "outras", None]
ROTULOS_CATEGORIA = {
    "operacional": "operacional",
    "pessoal": "pessoal",
    "financeira": "financeira",
    "tributaria": "tributária",
    "outras": "outras",
    None: "sem categoria",
}
CORES_CATEGORIA = {
    "operacional": "var(--accent)",
    "pessoal": "var(--ag0)",
    "financeira": "var(--crit)",
    "tributaria": "#A87B2C",
    "outras": "var(--mutd)",
    None: "var(--hair)",
}

_MESES_PT = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
             "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

_WIDE = "mart_financeiro.wide_despesas"
# Predicado padrão por loja × período (params: cod, ini, fim_exclusivo).
_WD = "tipo_registro='nota' AND codigo_loja=? AND data>=? AND data<?"


# ── Normalização de linhas do banco ──────────────────────────────────────────
def _norm(v: Any) -> Any:
    """Decimal -> float (pyodbc devolve DECIMAL como Decimal; a geometria usa float)."""
    return float(v) if isinstance(v, Decimal) else v


def _linhas(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return [{k: _norm(v) for k, v in r.items()} for r in execute_query(sql, params)]


def _f0(v: Any) -> float:
    return float(v) if v is not None else 0.0


# ── Aritmética de meses ──────────────────────────────────────────────────────
def _add_meses(d: date, n: int) -> date:
    """Soma n meses a uma âncora dia-1 (sempre devolve dia 1)."""
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def _ym(d: date) -> str:
    return f"{d:%Y-%m}"


def _rotulo_mes(d: date) -> str:
    return f"{_MESES_PT[d.month - 1]}/{d.year}"


def _parse_data(texto: str, campo: str) -> date:
    """Aceita 'AAAA-MM-DD' ou 'DD/MM/AAAA'."""
    t = texto.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    raise ValueError(
        f"`{campo}` '{t}' inválida — use 'AAAA-MM-DD' (ex.: '2026-05-01') "
        f"ou 'DD/MM/AAAA'."
    )


# ── Período ──────────────────────────────────────────────────────────────────
def parse_periodo(competencia: str, data_inicio: str, data_fim: str) -> Dict[str, Any]:
    """Resolve o período do relatório em um dos dois modos.

    - 'mes' (padrão): `competencia` 'MM/AAAA' (ou 'AAAA-MM'); vazio = mês
      corrente até hoje. Modo com KPIs completos (Δ vs média móvel, projeção
      de fechamento quando o mês está em andamento).
    - 'intervalo': `data_inicio`/`data_fim`; `data_fim` vazio = hoje. Não
      combine com `competencia`. A média móvel vira referência (3 meses
      anteriores ao mês do início) e não há projeção de fechamento.

    Também ancora aqui tudo que deriva do calendário: os 3 meses-base do KPI
    de média móvel, o mês previsto e os 3 meses FECHADOS da base da previsão.
    Levanta ValueError com mensagem de agente para entrada inválida, período
    anterior ao piso de dados (01/2024) ou início futuro.
    """
    hoje = date.today()
    mes_corrente = hoje.replace(day=1)
    t_comp = (competencia or "").strip()
    t_ini = (data_inicio or "").strip()
    t_fim = (data_fim or "").strip()

    if t_comp and (t_ini or t_fim):
        raise ValueError(
            "Use `competencia` OU `data_inicio`/`data_fim` — não os dois. "
            "Para um mês, prefira competencia='MM/AAAA'."
        )

    if t_ini or t_fim:
        if not t_ini:
            raise ValueError(
                "Intervalo sem começo: informe `data_inicio` (data_fim vazio = hoje)."
            )
        ini = _parse_data(t_ini, "data_inicio")
        fim = _parse_data(t_fim, "data_fim") if t_fim else hoje
        if ini > hoje:
            raise ValueError(f"data_inicio {ini} é futura — nada a relatar.")
        if fim < ini:
            raise ValueError(f"Intervalo invertido: {ini} > {fim}.")
        # data_fim futura é aparada em HOJE: não existe dado além de D-1, e um
        # rótulo "a 31/12" com mês previsto lá na frente sairia enganoso.
        fim = min(fim, hoje)
        modo = "intervalo"
        fim_ex = fim + timedelta(days=1)
        rotulo = f"{ini:%d/%m/%Y} a {fim:%d/%m/%Y}"
        mes_txt = None
    else:
        modo = "mes"
        if not t_comp:
            ini = mes_corrente
        else:
            m = re.fullmatch(r"(\d{2})/(\d{4})", t_comp)
            if m:
                mes, ano = int(m.group(1)), int(m.group(2))
            else:
                m = re.fullmatch(r"(\d{4})-(\d{2})", t_comp)
                if not m:
                    raise ValueError(
                        f"Competência '{t_comp}' inválida — use 'MM/AAAA' (ex.: '05/2026')."
                    )
                ano, mes = int(m.group(1)), int(m.group(2))
            if not 1 <= mes <= 12:
                raise ValueError(f"Competência '{t_comp}' inválida — mês deve ser 01..12.")
            ini = date(ano, mes, 1)
        if ini > hoje:
            raise ValueError(f"Competência {ini:%m/%Y} é futura — nada a relatar.")
        fim_ex = _add_meses(ini, 1)
        fim = fim_ex - timedelta(days=1)
        rotulo = _rotulo_mes(ini)
        mes_txt = f"{ini:%m/%Y}"

    if ini < PISO_DADOS:
        raise ValueError(
            f"O relatório de despesas por loja cobre de {PISO_DADOS:%m/%Y} em diante "
            f"— antes disso a loja da NF de compra quase não era preenchida no SAP "
            f"(período pedido começa em {ini:%m/%Y})."
        )

    mes_ancora = ini.replace(day=1)
    mes_final = fim.replace(day=1)
    corrente = fim_ex > hoje

    # Régua ÚNICA do relatório: os 3 meses-calendário imediatamente anteriores
    # ao mês do início do período ("maio compara com fev+mar+abr"). São
    # contíguos (uma faixa só) e sempre FECHADOS — são anteriores ao período.
    # Serve ao mesmo tempo como média móvel de comparação e como base do
    # PREVISTO: um mês só é previsível a partir dos 3 fechados que o antecedem.
    kpi_base_ini = _add_meses(mes_ancora, -3)
    kpi_base_fim_ex = mes_ancora
    kpi_base_meses = [_add_meses(kpi_base_ini, k) for k in range(3)]

    # Previsto × Realizado é do MÊS DO RELATÓRIO (nunca do mês seguinte): a base
    # de 3 fechados prevê o mês imediatamente após ela, que é o próprio mês
    # pedido. Prever o mês seguinte exigiria o mês do relatório já fechado —
    # seria extrapolar 2 meses a partir da mesma base. Em modo INTERVALO não
    # existe "o mês do relatório" (janela quebrada no meio do mês): a seção some.
    tem_previsto = modo == "mes"

    # Projeção de fechamento (run-rate) — só no mês corrente, com dado até D-1
    # (a wide reconstrói de madrugada com as NFs até ontem).
    dias_mes = (fim_ex - ini).days if modo == "mes" else None
    dias_com_dado = max((hoje - ini).days, 0) if (modo == "mes" and corrente) else None
    fator_projecao = None
    if modo == "mes" and corrente and dias_com_dado and dias_com_dado >= MIN_DIAS_PROJECAO:
        fator_projecao = dias_mes / dias_com_dado

    # Evolução mensal: janela terminando no último mês do período.
    evo_ini = _add_meses(mes_final, -(MESES_EVOLUCAO - 1))

    # Faixa única de meses a buscar (evolução + base). O mês do relatório já
    # está dentro de fim_ex — o realizado do previsto×realizado sai dele.
    mensal_ini = min(evo_ini, kpi_base_ini)
    mensal_fim_ex = fim_ex

    return {
        "modo": modo,
        "ini": ini,
        "fim": fim,
        "fim_ex": fim_ex,
        "rotulo": rotulo,
        "mes": mes_txt,
        "corrente": corrente,
        "posicao_ate": min(fim, hoje),
        "hoje": hoje,
        "mes_ancora": mes_ancora,
        "mes_final": mes_final,
        "qtd_meses": (mes_final.year - mes_ancora.year) * 12
                     + (mes_final.month - mes_ancora.month) + 1,
        "kpi_base_ini": kpi_base_ini,
        "kpi_base_fim_ex": kpi_base_fim_ex,
        "kpi_base_yms": [_ym(m) for m in kpi_base_meses],
        # base da média móvel invade o pré-piso (loja quase sem U_Loja) —
        # a média sai parcial e o delta inflado; o template avisa
        "base_antes_piso": kpi_base_ini < PISO_DADOS,
        # previsto × realizado: sempre do MÊS DO RELATÓRIO (só no modo mês)
        "tem_previsto": tem_previsto,
        "mes_alvo": mes_ancora if tem_previsto else None,
        "rotulo_alvo": _rotulo_mes(mes_ancora) if tem_previsto else None,
        # mês SEGUINTE: bloco de compromissos, só faz sentido com o mês do
        # relatório ainda aberto (num mês fechado o "seguinte" já é passado)
        "mes_seguinte": _add_meses(mes_ancora, 1) if (tem_previsto and corrente) else None,
        "rotulo_seguinte": (_rotulo_mes(_add_meses(mes_ancora, 1))
                            if (tem_previsto and corrente) else None),
        "dias_mes": dias_mes,
        "dias_com_dado": dias_com_dado,
        "fator_projecao": fator_projecao,
        "evo_ini": evo_ini,
        "mensal_ini": mensal_ini,
        "mensal_fim_ex": mensal_fim_ex,
    }


# ── Resolução de lojas ───────────────────────────────────────────────────────
def resolver_lojas(entrada: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Resolve `lojas` (códigos/nomes, vírgula) na dim_loja.

    Código numérico aceita com e sem zero à esquerda ('2' acha a '02'); nome
    faz LIKE. 0 ou 2+ candidatos viram pendência (o agente mostra a lista e
    pede para escolher — nunca adivinha). Retorna (resolvidas, pendencias).
    """
    resolvidas: List[Dict[str, Any]] = []
    pendencias: List[Dict[str, Any]] = []
    vistos: set = set()

    termos = [t.strip() for t in (entrada or "").replace(";", ",").split(",") if t.strip()]
    for termo in termos:
        if termo.isdigit():
            candidatos = _linhas(
                """SELECT codigo_loja, nome_loja FROM mart_comum.dim_loja
                   WHERE codigo_loja IN (?, ?)""",
                (termo, termo.zfill(2)))
        else:
            candidatos = _linhas(
                """SELECT codigo_loja, nome_loja FROM mart_comum.dim_loja
                   WHERE UPPER(codigo_loja) = UPPER(?)""", (termo,))
            if not candidatos:
                candidatos = _linhas(
                    """SELECT TOP 8 codigo_loja, nome_loja FROM mart_comum.dim_loja
                       WHERE nome_loja LIKE ? ORDER BY nome_loja""",
                    (f"%{termo.lower()}%",))
        if len(candidatos) == 1:
            c = candidatos[0]
            if c["codigo_loja"] not in vistos:
                vistos.add(c["codigo_loja"])
                resolvidas.append(c)
        else:
            pendencias.append({
                "termo": termo,
                "motivo": ("nenhuma loja encontrada" if not candidatos
                           else f"{len(candidatos)} lojas candidatas — peça para escolher"),
                "candidatos": [{"codigo_loja": c["codigo_loja"],
                                "nome_loja": c["nome_loja"]} for c in candidatos],
            })
    return resolvidas, pendencias


# ── Queries por loja (predicado _WD; params na ordem do texto SQL) ───────────
def _q_kpis(p: tuple, hoje: date) -> Dict[str, Any]:
    """Agregados-manchete da loja — NUNCA saem de lista truncada."""
    return _linhas(f"""
        SELECT COALESCE(SUM(valor), 0) AS total,
               COUNT(*) AS qtd_linhas,
               COUNT(DISTINCT id_documento) AS qtd_documentos,
               COUNT(DISTINCT codigo_fornecedor) AS qtd_fornecedores,
               COALESCE(SUM(CASE WHEN tipo_documento='credito' THEN valor ELSE 0 END), 0)
                   AS total_creditos,
               COALESCE(SUM(CASE WHEN is_intercompany='sim' THEN valor ELSE 0 END), 0)
                   AS total_intercompany,
               SUM(CASE WHEN data > ? THEN 1 ELSE 0 END) AS linhas_data_futura,
               COALESCE(SUM(CASE WHEN data > ? THEN valor ELSE 0 END), 0) AS total_futuro
        FROM {_WIDE} WHERE {_WD}""", (hoje, hoje, *p))[0]


def _q_mensal(cod: str, ini: date, fim_ex: date) -> Dict[str, Dict[str, float]]:
    """Totais mensais da loja numa faixa larga — alimenta evolução, média
    móvel, faixa da previsão e o realizado do mês previsto."""
    rows = _linhas(f"""
        SELECT FORMAT(data, 'yyyy-MM') AS ano_mes,
               SUM(valor) AS total, COUNT(*) AS qtd_linhas
        FROM {_WIDE} WHERE {_WD}
        GROUP BY FORMAT(data, 'yyyy-MM')""", (cod, ini, fim_ex))
    return {r["ano_mes"]: {"total": _f0(r["total"]),
                           "qtd_linhas": int(r["qtd_linhas"] or 0)} for r in rows}


def _q_por_categoria(p: tuple) -> List[Dict[str, Any]]:
    return _linhas(f"""
        SELECT categoria_despesa, SUM(valor) AS total,
               COUNT(DISTINCT id_documento) AS qtd_documentos
        FROM {_WIDE} WHERE {_WD}
        GROUP BY categoria_despesa""", p)


def _q_por_conta(p: tuple) -> List[Dict[str, Any]]:
    """Composição por conta contábil (o nome interessa; o código vai discreto)."""
    return _linhas(f"""
        SELECT conta_contabil, MAX(nome_conta) AS nome_conta,
               MAX(categoria_despesa) AS categoria_despesa,
               SUM(valor) AS total, COUNT(DISTINCT id_documento) AS qtd_documentos,
               COUNT(*) AS qtd_linhas
        FROM {_WIDE} WHERE {_WD}
        GROUP BY conta_contabil
        ORDER BY ABS(SUM(valor)) DESC""", p)


def _q_por_fornecedor(p: tuple) -> List[Dict[str, Any]]:
    return _linhas(f"""
        SELECT codigo_fornecedor, MAX(nome_fornecedor) AS nome_fornecedor,
               MAX(CASE WHEN is_intercompany='sim' THEN 'sim' ELSE 'nao' END) AS is_intercompany,
               SUM(valor) AS total, COUNT(DISTINCT id_documento) AS qtd_documentos
        FROM {_WIDE} WHERE {_WD}
        GROUP BY codigo_fornecedor
        ORDER BY ABS(SUM(valor)) DESC""", p)


def _q_centros(p: tuple) -> Dict[str, Any]:
    """Adoção do centro de custo (CC) e da compra ordem (CO) na LINHA + totais
    por CC e, dentro dele, por CO (campos em rampa: a seção do template se
    auto-dimensiona ao preenchimento). O agrupamento é pelo PAR (CC, CO) da
    linha — uma CO pode contribuir para mais de um CC, então não existe
    CO -> CC fixo."""
    adocao = _linhas(f"""
        SELECT COUNT(*) AS qtd_linhas,
               SUM(CASE WHEN codigo_centro_custo IS NOT NULL THEN 1 ELSE 0 END) AS com_centro,
               SUM(CASE WHEN codigo_compra_ordem IS NOT NULL THEN 1 ELSE 0 END) AS com_compra_ordem
        FROM {_WIDE} WHERE {_WD}""", p)[0]
    pares = _linhas(f"""
        SELECT codigo_centro_custo, MAX(nome_centro_custo) AS nome_centro_custo,
               codigo_compra_ordem, MAX(nome_compra_ordem) AS nome_compra_ordem,
               SUM(valor) AS total, COUNT(*) AS qtd_linhas
        FROM {_WIDE} WHERE {_WD}
          AND (codigo_centro_custo IS NOT NULL OR codigo_compra_ordem IS NOT NULL)
        GROUP BY codigo_centro_custo, codigo_compra_ordem""", p)
    grupos_map: Dict[Any, Dict[str, Any]] = {}
    for r in pares:
        g = grupos_map.setdefault(r["codigo_centro_custo"], {
            "codigo_centro_custo": r["codigo_centro_custo"],
            "nome_centro_custo": r["nome_centro_custo"],
            "total": 0.0, "qtd_linhas": 0, "compras_ordem": [],
        })
        g["total"] += _f0(r["total"])
        g["qtd_linhas"] += int(r["qtd_linhas"] or 0)
        g["compras_ordem"].append({
            "codigo_compra_ordem": r["codigo_compra_ordem"],
            "nome_compra_ordem": r["nome_compra_ordem"],
            "total": _f0(r["total"]),
            "qtd_linhas": int(r["qtd_linhas"] or 0),
        })
    # sem CC / sem CO vão para o fim do seu nível; o resto por materialidade
    grupos = sorted(grupos_map.values(),
                    key=lambda g: (g["codigo_centro_custo"] is None, -abs(g["total"])))
    for g in grupos:
        g["compras_ordem"].sort(
            key=lambda c: (c["codigo_compra_ordem"] is None, -abs(c["total"])))
    qtd = int(adocao["qtd_linhas"] or 0)
    return {
        "qtd_linhas": qtd,
        "com_centro": int(adocao["com_centro"] or 0),
        "com_compra_ordem": int(adocao["com_compra_ordem"] or 0),
        "pct_com_centro": (100.0 * int(adocao["com_centro"] or 0) / qtd) if qtd else 0.0,
        "grupos": grupos,
    }


def _q_docs_top(p: tuple) -> List[Dict[str, Any]]:
    """Os documentos mais materiais do período (agregado SQL). O teto do
    detalhe é aplicado AQUI, em documentos inteiros — nunca cortando linha no
    meio de um documento."""
    return _linhas(f"""
        SELECT TOP {LIMITE_DOCS_DETALHE} id_documento, SUM(valor) AS total
        FROM {_WIDE} WHERE {_WD}
        GROUP BY id_documento
        ORDER BY ABS(SUM(valor)) DESC, id_documento""", p)


def _q_linhas_docs(cod: str, ini: date, fim_ex: date,
                   ids: List[str]) -> List[Dict[str, Any]]:
    """Todas as linhas dos documentos selecionados (docs COMPLETOS — o total
    por documento fecha por construção)."""
    if not ids:
        return []
    ph = ",".join("?" for _ in ids)
    return _linhas(f"""
        SELECT id_documento, tipo_documento, doc_entry, numero_documento, data,
               tipo_nota, numero_linha, conta_contabil, nome_conta,
               categoria_despesa, descricao_despesa, observacoes,
               codigo_fornecedor, nome_fornecedor, codigo_item, nome_item,
               quantidade, valor, nome_centro_custo, nome_compra_ordem,
               is_intercompany
        FROM {_WIDE} WHERE {_WD} AND id_documento IN ({ph})
        ORDER BY id_documento, numero_linha""", (cod, ini, fim_ex, *ids))


def _q_recorrencia(cod: str, ini: date, fim_ex: date) -> List[Dict[str, Any]]:
    """Total mensal por par (fornecedor, conta). Uma chamada cobre a base E o
    mês do relatório (a faixa é contígua: a base termina onde o mês começa)."""
    return _linhas(f"""
        SELECT codigo_fornecedor, MAX(nome_fornecedor) AS nome_fornecedor,
               conta_contabil, MAX(nome_conta) AS nome_conta,
               MAX(categoria_despesa) AS categoria_despesa,
               FORMAT(data, 'yyyy-MM') AS ano_mes, SUM(valor) AS total
        FROM {_WIDE} WHERE {_WD}
        GROUP BY codigo_fornecedor, conta_contabil, FORMAT(data, 'yyyy-MM')""",
        (cod, ini, fim_ex))


def _q_fora_do_escopo(ini: date, fim_ex: date) -> Dict[str, float]:
    """Nota de honestidade (global, 1x por relatório): quanto do período NÃO
    aparece em NENHUM relatório de loja — despesa com nota sem loja atribuída
    (U_Loja vazio/nulo) e o braço 'sem_nota' inteiro (razão sem NF)."""
    r = _linhas(f"""
        SELECT COALESCE(SUM(CASE WHEN tipo_registro='nota'
                                  AND NULLIF(codigo_loja, '') IS NULL
                                 THEN valor END), 0) AS nota_sem_loja,
               SUM(CASE WHEN tipo_registro='nota'
                         AND NULLIF(codigo_loja, '') IS NULL
                        THEN 1 ELSE 0 END) AS qtd_nota_sem_loja,
               COALESCE(SUM(CASE WHEN tipo_registro='sem_nota' THEN valor END), 0)
                   AS sem_nota
        FROM {_WIDE} WHERE data >= ? AND data < ?""", (ini, fim_ex))[0]
    return {"nota_sem_loja": _f0(r["nota_sem_loja"]),
            "qtd_nota_sem_loja": int(r["qtd_nota_sem_loja"] or 0),
            "sem_nota": _f0(r["sem_nota"])}


# ── Pares (fornecedor × conta) por mês: base do fixo × variável ──────────────
def _montar_pares(rows: List[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Agrupa as linhas de `_q_recorrencia` em pares (fornecedor, conta) com o
    total de cada mês. Fonte ÚNICA do que é fixo × variável — serve tanto ao
    previsto × realizado quanto ao empilhado da evolução mensal."""
    pares: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in rows:
        chave = (r["codigo_fornecedor"], r["conta_contabil"])
        par = pares.setdefault(chave, {
            "codigo_fornecedor": r["codigo_fornecedor"],
            "nome_fornecedor": r["nome_fornecedor"] or "—",
            "conta_contabil": r["conta_contabil"],
            "nome_conta": r["nome_conta"] or "—",
            "categoria": r["categoria_despesa"],
            "por_mes": {},
        })
        par["por_mes"][r["ano_mes"]] = _f0(r["total"])
    return pares


def _chaves_recorrentes(pares: Dict[Tuple[str, str], Dict[str, Any]],
                        base_yms: List[str]) -> set:
    """RECORRENTE = par presente nos 3 meses-base. A definição é sempre a
    mesma, e vale para o histórico inteiro do gráfico: 'fixo' no mês de 2024 =
    quanto daquele mês veio das despesas que se repetem HOJE."""
    return {k for k, p in pares.items() if all(m in p["por_mes"] for m in base_yms)}


def _fixo_por_mes(pares: Dict[Tuple[str, str], Dict[str, Any]],
                  chaves: set) -> Dict[str, float]:
    """Soma mensal das recorrentes (todos os meses buscados)."""
    acc: Dict[str, float] = {}
    for k in chaves:
        for ym, v in pares[k]["por_mes"].items():
            acc[ym] = acc.get(ym, 0.0) + v
    return acc


# ── Previsto × Realizado do mês do relatório ─────────────────────────────────
def _montar_previsto_realizado(
    pares: Dict[Tuple[str, str], Dict[str, Any]], chaves_rec: set,
    per: Dict[str, Any], mensal: Dict[str, Dict[str, float]],
    total_realizado: float,
) -> Optional[Dict[str, Any]]:
    """Previsto × Realizado do MÊS DO RELATÓRIO, despesa a despesa.

    - PREVISTO = média móvel dos 3 meses fechados que antecedem o mês
      (per['kpi_base_*'] — a mesma régua do KPI do topo), decomposta em
      RECORRENTE (par fornecedor×conta presente nos 3 meses → média dos 3) e
      VARIÁVEL (o resto do total → média). Por construção,
      recorrente + variável = média móvel do total: a decomposição diz ONDE o
      dinheiro é previsível, não muda o número.
    - REALIZADO = o que de fato veio no mês do relatório, no mesmo par
      fornecedor×conta. Mês corrente ⇒ realizado PARCIAL (até a data de corte
      do DW): o par sem linha no mês vira "ainda não veio" — a tabela funciona
      como checklist do que falta lançar. Mês fechado ⇒ backtest do método.

    Só existe no modo mês (per['tem_previsto']); em intervalo devolve None.
    Devolve None também quando a loja não tem NENHUMA despesa na base (loja
    nova/inativa — prever seria inventar número).
    """
    if not per["tem_previsto"]:
        return None
    base_yms: List[str] = per["kpi_base_yms"]
    ym_alvo = _ym(per["mes_alvo"])
    totais_base = [mensal.get(m, {}).get("total", 0.0) for m in base_yms]
    if all(abs(t) < 0.005 for t in totais_base):
        return None

    recorrentes: List[Dict[str, Any]] = []
    variaveis: List[Dict[str, Any]] = []
    recorrente_por_mes = {m: 0.0 for m in base_yms}
    for chave, par in pares.items():
        if chave in chaves_rec:
            valores = [par["por_mes"][m] for m in base_yms]
            par["valores"] = valores
            par["previsto"] = sum(valores) / 3.0
            # None (não 0.0) = par SEM lançamento no mês do relatório. Distinto
            # de 0,00, que é nota e devolução se anulando.
            par["realizado"] = par["por_mes"].get(ym_alvo)
            par["nao_veio"] = ym_alvo not in par["por_mes"]
            recorrentes.append(par)
            for m in base_yms:
                recorrente_por_mes[m] += par["por_mes"][m]
        else:
            # VARIÁVEL = par que NÃO veio nos 3 meses-base (compra pontual,
            # fornecedor eventual). O total variável continua sendo calculado
            # por RESÍDUO (total − recorrente, mais abaixo) — esta lista é a
            # decomposição do mesmo número, para o drill: cada par entra pela
            # soma dos meses-base em que apareceu ÷ 3 (mesma média móvel) e
            # pelo que lançou no mês do relatório.
            na_base = [par["por_mes"][m] for m in base_yms if m in par["por_mes"]]
            par["meses_na_base"] = len(na_base)
            par["previsto"] = sum(na_base) / 3.0
            par["realizado"] = par["por_mes"].get(ym_alvo)
            # sem NENHUM mês-base = fornecedor × conta que estreia no mês
            par["novo"] = not na_base
            if abs(par["previsto"]) > 0.005 or par["realizado"] is not None:
                variaveis.append(par)

    recorrentes.sort(key=lambda x: -abs(x["previsto"]))
    recorrente_previsto = sum(x["previsto"] for x in recorrentes)
    variavel_previsto = sum(
        mensal.get(m, {}).get("total", 0.0) - recorrente_por_mes[m] for m in base_yms
    ) / 3.0
    total_previsto = recorrente_previsto + variavel_previsto

    # realizado: recorrente = soma dos pares que vieram; variável = o resto do
    # total do mês (mesma decomposição do previsto, aplicada ao realizado)
    recorrente_realizado = sum(x["realizado"] or 0.0 for x in recorrentes)
    variavel_realizado = total_realizado - recorrente_realizado

    # participação da recorrência na despesa dos meses-base (métrica honesta:
    # sobre o observado, não sobre o previsto)
    soma_base = sum(totais_base)
    soma_recorrente_base = sum(recorrente_por_mes.values())
    pct_recorrente = (100.0 * soma_recorrente_base / soma_base) if abs(soma_base) > 0.005 else None

    exibidas = recorrentes[:LIMITE_RECORRENTES_EXIBIDAS]
    resto = recorrentes[LIMITE_RECORRENTES_EXIBIDAS:]
    faltando = [x for x in recorrentes if x["nao_veio"]]

    # cauda variável: ordena pelo lado que pesar mais (uma compra pontual grande
    # do mês e uma variável histórica que não repetiu importam igualmente)
    variaveis.sort(key=lambda x: -max(abs(x["previsto"]), abs(x["realizado"] or 0.0)))
    variaveis_exibidas = variaveis[:LIMITE_VARIAVEIS_EXIBIDAS]
    # resto por SUBTRAÇÃO do total (não por soma da cauda): a coluna do drill
    # fecha com a linha "+ variável" da tabela principal por construção
    resto_var_previsto = variavel_previsto - sum(x["previsto"] for x in variaveis_exibidas)
    resto_var_realizado = variavel_realizado - sum(x["realizado"] or 0.0
                                                   for x in variaveis_exibidas)

    # COMPROMISSOS do mês seguinte — só com o mês do relatório ainda ABERTO
    # (num mês fechado o "seguinte" já é passado). Não é um segundo número de
    # previsão: é a lista do que está contratado + a faixa do que é aposta.
    # Decisão do usuário 17/08/2026, depois de medir que NENHUM método bate a
    # média móvel de 3 e que todos erram 25-38% o total de um mês — o valor
    # está em separar o comprometido do apostado, não em refinar o ponto.
    compromissos = None
    if per["mes_seguinte"] is not None:
        compromissos = {
            "rotulo": per["rotulo_seguinte"],
            "recorrentes": exibidas,
            "resto_qtd": len(resto),
            "resto_previsto": sum(x["previsto"] for x in resto),
            "qtd_recorrentes": len(recorrentes),
            "comprometido": recorrente_previsto,
            "variavel_esperada": variavel_previsto,
            "total": total_previsto,
        }

    return {
        "compromissos": compromissos,
        "mes": per["mes_alvo"],
        "rotulo": per["rotulo_alvo"],
        "base_yms": base_yms,
        "ym_alvo": ym_alvo,
        "totais_base": totais_base,
        "base_incompleta": any(abs(t) < 0.005 for t in totais_base),
        # mês do relatório ainda em curso: o realizado é parcial por construção
        "parcial": per["corrente"],
        "data_corte": per["posicao_ate"],
        "recorrente_previsto": recorrente_previsto,
        "variavel_previsto": variavel_previsto,
        "total_previsto": total_previsto,
        "recorrente_realizado": recorrente_realizado,
        "variavel_realizado": variavel_realizado,
        "total_realizado": total_realizado,
        "delta_total": total_realizado - total_previsto,
        "delta_pct": ((total_realizado - total_previsto) / total_previsto * 100.0
                      if abs(total_previsto) > 0.005 else None),
        "faixa_min": min(totais_base),
        "faixa_max": max(totais_base),
        "qtd_recorrentes": len(recorrentes),
        "pct_recorrente": pct_recorrente,
        "recorrentes": exibidas,
        "resto_qtd": len(resto),
        "resto_previsto": sum(x["previsto"] for x in resto),
        "resto_realizado": sum(x["realizado"] or 0.0 for x in resto),
        # decomposição da parte VARIÁVEL (drill "o que é variável")
        "variaveis": variaveis_exibidas,
        "qtd_variaveis": len(variaveis),
        "qtd_variaveis_novos": sum(1 for x in variaveis if x["novo"]),
        "variaveis_resto_qtd": len(variaveis) - len(variaveis_exibidas),
        "variaveis_resto_previsto": resto_var_previsto,
        "variaveis_resto_realizado": resto_var_realizado,
        "qtd_faltando": len(faltando),
        "valor_faltando": sum(x["previsto"] for x in faltando),
    }


# ── Detalhe nota a nota ──────────────────────────────────────────────────────
def _montar_docs(rows: List[Dict[str, Any]], qtd_docs_sql: int) -> Dict[str, Any]:
    """Agrupa as linhas (já restritas aos docs do teto, COMPLETOS) em
    documentos e ordena por materialidade (|total|). `qtd_docs_sql` é a
    contagem REAL de documentos do período (COUNT DISTINCT do KPI) — é ela que
    decide o aviso de truncamento, nunca a contagem do subconjunto."""
    docs_map: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        doc = docs_map.get(r["id_documento"])
        if doc is None:
            doc = docs_map[r["id_documento"]] = {
                "id_documento": r["id_documento"],
                "tipo_documento": r["tipo_documento"],
                "numero_documento": r["numero_documento"],
                "data": r["data"],
                "tipo_nota": r["tipo_nota"],
                "fornecedor_codigo": r["codigo_fornecedor"],
                "fornecedor_nome": r["nome_fornecedor"] or "—",
                "observacoes": r["observacoes"],
                "intercompany": r["is_intercompany"] == "sim",
                "total": 0.0,
                "linhas": [],
            }
        doc["total"] += _f0(r["valor"])
        doc["linhas"].append({
            "numero_linha": r["numero_linha"],
            "descricao": r["descricao_despesa"] or "—",
            "nome_conta": r["nome_conta"] or "—",
            "conta_contabil": r["conta_contabil"],
            "categoria": r["categoria_despesa"],
            "codigo_item": r["codigo_item"],
            "quantidade": r["quantidade"],
            "centro": r["nome_centro_custo"],
            "compra_ordem": r["nome_compra_ordem"],
            "valor": _f0(r["valor"]),
        })

    docs = sorted(docs_map.values(),
                  key=lambda d: (-abs(d["total"]), d["numero_documento"] or ""))
    return {
        "docs": docs,
        "qtd_docs_total": qtd_docs_sql,
        "truncado_docs": qtd_docs_sql > len(docs),
    }


# ── Montagem por loja ────────────────────────────────────────────────────────
def _rotulo_curto(texto: Optional[str], n: int = 34) -> str:
    """Trunca rótulo de gráfico (o tooltip carrega o texto completo)."""
    t = texto or "—"
    return t if len(t) <= n else t[: n - 1] + "…"


def _contexto_loja(loja: Dict[str, Any], per: Dict[str, Any]) -> Dict[str, Any]:
    """Contexto completo de UMA loja (KPIs, composições, evolução, previsto ×
    realizado e detalhe nota a nota)."""
    cod = loja["codigo_loja"]
    p = (cod, per["ini"], per["fim_ex"])
    p_base = (cod, per["kpi_base_ini"], per["kpi_base_fim_ex"])

    kpis = _q_kpis(p, per["hoje"])
    mensal = _q_mensal(cod, per["mensal_ini"], per["mensal_fim_ex"])
    cat_periodo = _q_por_categoria(p)
    cat_base = _q_por_categoria(p_base)
    contas = _q_por_conta(p)
    fornecedores = _q_por_fornecedor(p)
    centros = _q_centros(p)
    docs_top = _q_docs_top(p)
    detalhe = _montar_docs(
        _q_linhas_docs(cod, per["ini"], per["fim_ex"],
                       [d["id_documento"] for d in docs_top]),
        int(kpis["qtd_documentos"] or 0))

    total = _f0(kpis["total"])
    total_futuro = _f0(kpis["total_futuro"])

    # UMA query de pares (fornecedor × conta) × mês cobre a janela inteira do
    # relatório: alimenta o previsto × realizado E o empilhado fixo/variável da
    # evolução (`mensal_ini` já é o menor entre a janela do gráfico e a base).
    pares = _montar_pares(_q_recorrencia(cod, per["mensal_ini"], per["fim_ex"]))
    chaves_rec = _chaves_recorrentes(pares, per["kpi_base_yms"])
    fixo_mes = _fixo_por_mes(pares, chaves_rec)
    previsto_realizado = _montar_previsto_realizado(
        pares, chaves_rec, per, mensal, total)

    # média móvel dos 3 meses anteriores ao mês do início do período. No modo
    # mês ela É o previsto (a régua é uma só — ver _montar_previsto_realizado).
    media_3m = sum(mensal.get(m, {}).get("total", 0.0) for m in per["kpi_base_yms"]) / 3.0

    # comparável vs a média: mês fechado usa o total; mês corrente usa a
    # projeção de fechamento (run-rate D-1); intervalo não compara (referência).
    # Linha com data FUTURA (NF pós-datada dentro do mês) entra 1x, sem passar
    # pelo fator — o run-rate projetaria duas vezes o que já está lançado.
    projecao = ((total - total_futuro) * per["fator_projecao"] + total_futuro
                if per["modo"] == "mes" and per["corrente"] and per["fator_projecao"]
                else None)
    if per["modo"] == "mes" and not per["corrente"]:
        comparavel = total
    else:
        comparavel = projecao
    delta_pct = ((comparavel - media_3m) / media_3m * 100.0
                 if comparavel is not None and abs(media_3m) > 0.005 else None)

    kpis_ctx = {
        "total": total,
        "qtd_linhas": int(kpis["qtd_linhas"] or 0),
        "qtd_documentos": int(kpis["qtd_documentos"] or 0),
        "qtd_fornecedores": int(kpis["qtd_fornecedores"] or 0),
        "total_creditos": _f0(kpis["total_creditos"]),
        "total_intercompany": _f0(kpis["total_intercompany"]),
        "linhas_data_futura": int(kpis["linhas_data_futura"] or 0),
        "media_3m": media_3m,
        "projecao": projecao,
        "delta_pct": delta_pct,
        "media_mensal_intervalo": (total / per["qtd_meses"]
                                   if per["modo"] == "intervalo" and per["qtd_meses"] > 1
                                   else None),
    }

    # composição por categoria, com a média 3M por categoria ao lado (mesma
    # régua do KPI; categoria que só existe na base = "despesa que sumiu")
    base_map = {r["categoria_despesa"]: _f0(r["total"]) / 3.0 for r in cat_base}
    per_map = {r["categoria_despesa"]: r for r in cat_periodo}
    categorias = []
    for chave in [c for c in ORDEM_CATEGORIAS if c in per_map or c in base_map] + \
                 sorted({*per_map, *base_map} - set(ORDEM_CATEGORIAS), key=lambda x: x or ""):
        r = per_map.get(chave, {})
        valor = _f0(r.get("total"))
        media_cat = base_map.get(chave, 0.0)
        comp_cat = (valor * per["fator_projecao"]
                    if projecao is not None else
                    (valor if per["modo"] == "mes" and not per["corrente"] else None))
        categorias.append({
            "chave": chave,
            "rotulo": ROTULOS_CATEGORIA.get(chave, chave or "sem categoria"),
            "cor": CORES_CATEGORIA.get(chave, "var(--mutd)"),
            "valor": valor,
            "qtd_documentos": int(r.get("qtd_documentos") or 0),
            "media_3m": media_cat,
            "delta_pct": ((comp_cat - media_cat) / media_cat * 100.0
                          if comp_cat is not None and abs(media_cat) > 0.005 else None),
            "pct_do_total": (100.0 * valor / total) if abs(total) > 0.005 else None,
        })
    categorias.sort(key=lambda c: -abs(c["valor"]))

    # composição por conta (top N + resto agregado; código discreto no template)
    contas_exibidas = contas[:LIMITE_CONTAS_EXIBIDAS]
    contas_resto = contas[LIMITE_CONTAS_EXIBIDAS:]
    for c in contas_exibidas:
        c["total"] = _f0(c["total"])
        c["cor_categoria"] = CORES_CATEGORIA.get(c["categoria_despesa"], "var(--mutd)")

    # fornecedores (top N + resto) + gráfico
    forn_exibidos = fornecedores[:LIMITE_FORNECEDORES_EXIBIDOS]
    forn_resto = fornecedores[LIMITE_FORNECEDORES_EXIBIDOS:]
    for f in forn_exibidos:
        f["total"] = _f0(f["total"])
        f["nome_fornecedor"] = f["nome_fornecedor"] or "—"

    # evolução mensal EMPILHADA: fixo (as recorrentes de hoje) × variável, para
    # dar noção de grandeza E de composição na mesma barra. % de cada faixa
    # DENTRO dela + total do mês no topo, sem centavos (com 13 colunas os
    # rótulos vizinhos se sobrepunham); o valor por faixa fica no tooltip.
    # Mês de total NEGATIVO (devolução > compra) e faixa negativa entram como 0:
    # o empilhado só desenha magnitudes positivas; o rodapé do gráfico avisa.
    evo_meses = [_add_meses(per["evo_ini"], k) for k in range(MESES_EVOLUCAO)]
    evo_rotulos, evo_dados, tem_evo = [], {}, False
    for m in evo_meses:
        ym = _ym(m)
        rot = mes_br(ym)
        evo_rotulos.append(rot)
        total_m = mensal.get(ym, {}).get("total", 0.0)
        fixo_m = fixo_mes.get(ym, 0.0)
        evo_dados[(rot, "fixo")] = max(fixo_m, 0.0)
        evo_dados[(rot, "variável")] = max(total_m - fixo_m, 0.0)
        tem_evo = tem_evo or total_m > 0
    graf = {
        "evolucao": graficos.empilhadas(
            evo_rotulos, [("fixo", "var(--accent)"), ("variável", "var(--ag0)")],
            evo_dados, largura=980, altura=250, rotulo_pct=True,
            rolagem=True, fmt="moeda_int") if tem_evo else None,
        "fornecedores": graficos.barras_h(
            [(_rotulo_curto(f["nome_fornecedor"]), f["total"],
              f"{f['nome_fornecedor']}: {moeda(f['total'])} em "
              f"{f['qtd_documentos']} documento(s)")
             for f in forn_exibidos[:10] if f["total"] > 0]),
    }

    flags = {
        "tem_despesa": kpis_ctx["qtd_linhas"] > 0,
        "tem_creditos": abs(kpis_ctx["total_creditos"]) > 0.005,
        "tem_intercompany": abs(kpis_ctx["total_intercompany"]) > 0.005,
        "tem_data_futura": kpis_ctx["linhas_data_futura"] > 0,
        "tem_centro": bool(centros["grupos"]),
        "truncado_docs": detalhe["truncado_docs"],
    }

    return {
        "loja": {"codigo": cod, "nome": loja["nome_loja"] or f"loja {cod}"},
        "kpis": kpis_ctx,
        "categorias": categorias,
        "contas": contas_exibidas,
        "contas_resto": {"qtd": len(contas_resto),
                         "total": sum(_f0(c["total"]) for c in contas_resto)},
        "fornecedores": forn_exibidos,
        "fornecedores_resto": {"qtd": len(forn_resto),
                               "total": sum(_f0(f["total"]) for f in forn_resto)},
        "centros": centros,
        "previsto_realizado": previsto_realizado,
        "docs": detalhe["docs"],
        "qtd_docs_total": detalhe["qtd_docs_total"],
        "graficos": graf,
        "flags": flags,
    }


# ── Capa (2+ lojas) ──────────────────────────────────────────────────────────
def _capa(lojas_ok: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Resumo do escopo + ranking — derivado dos contextos por loja (que por
    sua vez vêm de agregados SQL; nada aqui sai de lista truncada).

    `media_3m` é o PREVISTO do mês no modo mês (mesma régua) — o ranking não
    tem coluna de previsão separada: seria o mesmo número.
    """
    ranking = sorted(lojas_ok, key=lambda l: -abs(l["kpis"]["total"]))
    linhas = [{
        "codigo": l["loja"]["codigo"],
        "nome": l["loja"]["nome"],
        "total": l["kpis"]["total"],
        "qtd_documentos": l["kpis"]["qtd_documentos"],
        "media_3m": l["kpis"]["media_3m"],
        "delta_pct": l["kpis"]["delta_pct"],
        "maior_categoria": (l["categorias"][0]["rotulo"]
                            if l["categorias"] and abs(l["categorias"][0]["valor"]) > 0.005
                            else "—"),
    } for l in ranking]
    kpis = {
        "total": sum(l["total"] for l in linhas),
        "media_3m": sum(l["media_3m"] for l in linhas),
        "qtd_lojas": len(linhas),
        "qtd_documentos": sum(l["qtd_documentos"] for l in linhas),
    }
    grafico = graficos.barras_h(
        [(_rotulo_curto(l["nome"], 28), l["total"],
          f"{l['nome']}: {moeda(l['total'])} em {l['qtd_documentos']} documento(s)")
         for l in linhas if l["total"] > 0][:20])
    return {"kpis": kpis, "ranking": linhas, "grafico": grafico}


# ── Contexto completo ────────────────────────────────────────────────────────
def montar_contexto(
    resolvidas: List[Dict[str, Any]], per: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Executa todas as queries do escopo e devolve (contexto, falhas) prontos
    para `render.renderizar('despesas.html.j2', contexto)`.

    Falha de UMA loja não derruba o lote: a seção dela vira um card de falha
    no HTML e um item em `falhas` no retorno da tool.
    """
    secoes: List[Dict[str, Any]] = []
    falhas: List[Dict[str, Any]] = []
    for loja in resolvidas:
        try:
            secoes.append(_contexto_loja(loja, per))
        except Exception as e:  # noqa: BLE001 — isola a falha da loja
            falha = {"codigo": loja.get("codigo_loja"),
                     "nome": loja.get("nome_loja"), "erro": str(e)}
            falhas.append(falha)
            secoes.append({"falha": falha})

    ok = [s for s in secoes if "falha" not in s]

    try:
        fora_escopo = _q_fora_do_escopo(per["ini"], per["fim_ex"])
    except Exception:  # noqa: BLE001 — nota de escopo não derruba o relatório
        fora_escopo = None

    if len(resolvidas) == 1 and ok:
        descricao = ok[0]["loja"]["nome"]
    elif len(resolvidas) == 1:
        descricao = str(resolvidas[0].get("nome_loja") or "1 loja")
    else:
        descricao = f"{len(resolvidas)} lojas"

    contexto = {
        "escopo": {
            "multi": len(resolvidas) > 1,
            "descricao": descricao,
            "qtd_lojas": len(resolvidas),
        },
        "periodo": {
            "modo": per["modo"],
            "rotulo": per["rotulo"],
            "mes": per["mes"],
            "ini": per["ini"],
            "fim": per["fim"],
            "corrente": per["corrente"],
            "posicao_ate": per["posicao_ate"],
            "qtd_meses": per["qtd_meses"],
            "base_yms": per["kpi_base_yms"],
            "base_antes_piso": per["base_antes_piso"],
            "dias_com_dado": per["dias_com_dado"],
            # previsto × realizado só existe no modo mês (ver parse_periodo)
            "tem_previsto": per["tem_previsto"],
            "rotulo_alvo": per["rotulo_alvo"],
        },
        "capa": _capa(ok) if len(resolvidas) > 1 and ok else None,
        "lojas": secoes,
        "fora_escopo": fora_escopo,
        # limites exibidos na metodologia — fonte única aqui, nunca hardcoded no template
        "limites": {"docs_detalhe": LIMITE_DOCS_DETALHE,
                    "recorrentes": LIMITE_RECORRENTES_EXIBIDAS},
        "posicao_de": date.today(),
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }
    return contexto, falhas
