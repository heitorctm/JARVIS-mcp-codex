#!/usr/bin/env python3
"""Camada de DADOS do relatório da DRE — V6 (19/11/2026, PLANO_relatorio_dre_co_cc.md).

A DRE do mês sai SEMPRE completa (regra do usuário de 19/11/2026: "quem quiser
segregar mexe nos filtros"), e a página filtra só por COMPRA ORDEM e CENTRO DE
CUSTO. A classificação é do dbt: cada linha da fato_dre_lojas e do detalhe já
traz a CO e o CC (nunca nulos — 'SEM_CO'/'SEM_CC' quando não há preenchimento;
PLANO_dre_classificacao_co_cc.md). Este módulo só lê, soma e monta o contexto.

Fontes (todas mart_*; a tool não lê int):
- mart_financeiro.fato_dre_lojas — a DRE mensal, somada por conta × CO × CC: a
  fonte de TODOS os números (matriz, tiles, resumos e o retorno da tool);
- mart_financeiro.fato_dre_lojas_detalhe — o drill: a receita e o CMV somados
  por documento (com o nº e o cliente da NF, de mart_vendas.fato_vendas; a NF de
  doação, que a fato_vendas não conta, pela mart_financeiro.
  fato_contas_a_receber) e a despesa por documento (NF de entrada, esboço e
  lançamento manual, como no relatório "DRE por linha" do SAP), a bonificação
  lançada na conta (o lançamento manual) e as deduções lançadas pelo financeiro
  (o estorno de receita e os impostos sobre venda: a NF de entrada da guia e o
  lançamento manual). A bonificação ESTIMADA
  (eh_estimativa = 'sim', os meses em que a fato ainda não lê a conta) não tem
  drill: o memorial é a fórmula;
- mart_financeiro.fato_dre_rateios — os rateios da DRE que o financeiro digita no
  SAP (o custo de gerência dividido pelas unidades). É uma fato À PARTE, sem
  conta e sem documento; o relatório lê as linhas com situacao = 'atribuida' (os
  tipos que entram na DRE são regra do dbt) do MÊS pedido — a fato só tem o mês,
  sem ano. Têm bloco próprio, "Rateios", depois de "Outras despesas", com um nó
  por tipo de rateio, e entram como despesa (a fato traz o valor positivo; aqui
  ele entra negativo). Cada linha digitada aparece com o nome do rateio, a CO e
  o CC, na mesma lista em que as contas mostram os documentos.

O contexto leva a árvore do demonstrativo com os valores da DRE inteira (o
estado inicial da página) e a ILHA de dados (JSON) que o JavaScript do template
usa para recalcular tudo quando os filtros mudam: as opções de CO e de CC, as
células conta × CO × CC e os documentos. A soma dos documentos de (conta, CO,
CC) é a célula (o detalhe conserva a fato — teste fato_dre_lojas_detalhe_
conservacao do JARVIS-dbt), exceto na bonificação estimada, que não tem documento.

O verbete `dre_loja` do glossário vive no core/glossario.py.
"""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from core.db import execute_query

# Pisos CASADOS às vars do dbt (manutenção: mudou a var, muda aqui):
#   dre_lojas_data_inicio='2026-01-01', dre_lojas_despesa_data_inicio='2026-08-01'.
PISO_RECEITA = date(2026, 1, 1)
PISO_DESPESA = date(2026, 8, 1)

# Teto de segurança das consultas de documentos do mês (a matriz e os totais
# nunca saem de lista truncada; se o teto cortar, a página avisa).
LIMITE_DOCUMENTOS = 80000
TOLERANCIA = 0.005

_FATO = "mart_financeiro.fato_dre_lojas"
_DETALHE = "mart_financeiro.fato_dre_lojas_detalhe"
_FVENDAS = "mart_vendas.fato_vendas"
_FRECEBER = "mart_financeiro.fato_contas_a_receber"
_DIMPARC = "mart_comum.dim_parceiro"
_RATEIOS = "mart_financeiro.fato_dre_rateios"

_MESES_PT = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
             "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

# Blocos do demonstrativo (grupo_dre da fato) e os subtotais intercalados.
# `soma` = os blocos que o subtotal acumula. As outras receitas operacionais (o
# item 3.1.4: frete e bonificação) ficam entre o CMV e o lucro bruto: somam nele e
# não na receita líquida (regra do usuário de 10/12/2026; o grupo vem da fato). O
# bloco de rateios não tem grupo: vem de uma fato à parte e é preenchido por
# _anexar_rateios.
_BLOCOS = [
    {"id": "receita", "grupo": "receita_liquida", "rotulo": "Receita e deduções"},
    {"id": "rl", "subtotal": "Receita líquida", "soma": ["receita"]},
    {"id": "cmv", "grupo": "custo_mercadorias_vendidas",
     "rotulo": "CMV (custo das mercadorias vendidas)", "chip": "calculado"},
    {"id": "outras_rec", "grupo": "outras_receitas_operacionais",
     "rotulo": "Outras receitas operacionais"},
    {"id": "lb", "subtotal": "Lucro bruto", "soma": ["receita", "cmv", "outras_rec"]},
    {"id": "custos", "grupo": "custos_diretos_comercio",
     "rotulo": "Custos diretos do comércio", "despesa": True},
    {"id": "despesas", "grupo": "despesas_operacionais",
     "rotulo": "Despesas operacionais", "despesa": True},
    {"id": "outras_desp", "grupo": "outras_despesas",
     "rotulo": "Outras despesas", "despesa": True},
    {"id": "rateios", "rateios": True, "rotulo": "Rateios", "despesa": True},
    {"id": "rp", "subtotal": "Resultado do período",
     "soma": ["receita", "cmv", "outras_rec", "custos", "despesas", "outras_desp", "rateios"]},
]
_BLOCOS_DESPESA = ["custos", "despesas", "outras_desp", "rateios"]
_SOMA = {b["id"]: b["soma"] for b in _BLOCOS if "subtotal" in b}

# Os rateios da DRE vêm de uma fato à parte, sem conta contábil: têm bloco próprio,
# depois de "Outras despesas" (decisão do usuário de 10/12/2026), com um nó por
# tipo de rateio direto abaixo dele. QUAIS tipos entram é regra do dbt (situacao =
# 'atribuida' na fato), não daqui.
_BLOCO_RATEIOS = "rateios"
_LINHA_RATEIO = "rateio"

# Encaixe de apresentação ditado pelo usuário (19/10/2026): a comissão fica sob
# despesas com pessoal.
_CONTA_PARA_SUBGRUPO = {"4.2.1.07.030": "4.2.1.01"}

_TIPO_DESPESA = {"nf_entrada": "NF de entrada", "esboco": "esboço de NF",
                 "lancamento_manual": "lançamento manual", "pagamento": "pagamento",
                 "recebimento": "recebimento", "outro": "lançamento"}
_TIPO_RECEITA = {"nf": "NF", "nf_estorno": "estorno da NF", "devolucao": "devolução",
                 "devolucao_estorno": "estorno da devolução"}


# ── Utilidades ────────────────────────────────────────────────────────────────
def _norm_v(v: Any) -> Any:
    return float(v) if isinstance(v, Decimal) else v


def _linhas(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return [{k: _norm_v(v) for k, v in r.items()} for r in execute_query(sql, params)]


def _f0(v: Any) -> float:
    return float(v) if v is not None else 0.0


def _rotulo_gaveta(texto: Optional[str]) -> Tuple[str, str]:
    """'4.2.1 despesas operacionais' → ('4.2.1', 'Despesas operacionais')."""
    t = (texto or "").strip()
    if not t:
        return "", "sem gaveta"
    cod, _, nome = t.partition(" ")
    nome = nome.strip()
    return cod, (nome[:1].upper() + nome[1:]) if nome else cod


def _data_curta(v: Any) -> str:
    if isinstance(v, datetime):
        v = v.date()
    return f"{v:%d/%m}" if isinstance(v, date) else ""


def parse_periodo(competencia: str) -> Dict[str, Any]:
    """Competência 'MM/AAAA' (aceita 'AAAA-MM'); vazio = mês corrente (parcial).
    ValueError com mensagem para o agente quando o formato é inválido ou a
    competência é anterior ao piso (01/2026). Competência FUTURA é aceita: a NF
    de entrada parcelada cai no mês de vencimento de cada parcela, então o mês
    futuro tem só essa despesa (`futuro`)."""
    import re
    hoje = date.today()
    t = (competencia or "").strip()
    if not t:
        ini = hoje.replace(day=1)
    else:
        m = re.fullmatch(r"(\d{2})/(\d{4})", t)
        if m:
            mes, ano = int(m.group(1)), int(m.group(2))
        else:
            m = re.fullmatch(r"(\d{4})-(\d{2})", t)
            if not m:
                raise ValueError(f"Competência '{t}' inválida — use 'MM/AAAA' (ex.: '10/2026').")
            ano, mes = int(m.group(1)), int(m.group(2))
        if not 1 <= mes <= 12:
            raise ValueError(f"Competência '{t}' inválida — mês deve ser 01..12.")
        ini = date(ano, mes, 1)
    if ini < PISO_RECEITA:
        raise ValueError(f"A DRE cobre de {PISO_RECEITA:%m/%Y} em diante "
                         f"(competência pedida: {ini:%m/%Y}).")
    fim_ex = date(ini.year + ini.month // 12, ini.month % 12 + 1, 1)
    futuro = ini > hoje
    return {
        "ini": ini,
        "fim": fim_ex - timedelta(days=1),
        "rotulo": f"{_MESES_PT[ini.month - 1]}/{ini.year}",
        "mes": f"{ini:%m/%Y}",
        "futuro": futuro,
        "corrente": (not futuro) and fim_ex > hoje,
        "tem_despesa": ini >= PISO_DESPESA,
    }


# ── Consultas ─────────────────────────────────────────────────────────────────
def _q_matriz(ini: date) -> List[Dict[str, Any]]:
    """A DRE do mês por conta × CO × CC (a densificação da fato traz linhas
    zeradas: elas dão a estrutura do demonstrativo)."""
    return _linhas(f"""
        SELECT f.grupo_dre, f.linha_dre, MIN(f.ordem_linha_dre) AS ordem_linha_dre,
               f.conta_contabil, MAX(f.nome_conta) AS nome_conta,
               MAX(f.conta_razao) AS conta_razao,
               MAX(f.gaveta_grupo) AS gaveta_grupo, MAX(f.gaveta_subgrupo) AS gaveta_subgrupo,
               MAX(f.eh_estimativa) AS eh_estimativa,
               f.codigo_compra_ordem, MAX(f.nome_compra_ordem) AS nome_compra_ordem,
               f.codigo_centro_custo, MAX(f.nome_centro_custo) AS nome_centro_custo,
               SUM(f.valor) AS valor,
               SUM(COALESCE(f.valor_base_estimativa, 0)) AS base,
               SUM(f.qtd_lancamentos) AS qtd
        FROM {_FATO} f
        WHERE f.competencia = ?
        GROUP BY f.grupo_dre, f.linha_dre, f.conta_contabil,
                 f.codigo_compra_ordem, f.codigo_centro_custo""", (ini,))


def _q_documentos_receita(ini: date) -> List[Dict[str, Any]]:
    """Receita e CMV por conta × CO × CC × documento: o documento do lançamento
    (NF, estorno, devolução) e a NF que atribui, com o nº e o cliente."""
    return _linhas(f"""
        WITH d AS (
            SELECT origem, linha_dre, conta_contabil,
                   codigo_compra_ordem AS co, codigo_centro_custo AS cc,
                   documento_lancamento AS doc, doc_entry_lancamento AS de,
                   doc_entry_nf_atribuicao AS nf,
                   MIN(data_documento) AS data_doc,
                   SUM(valor) AS valor, SUM(COALESCE(valor_base, 0)) AS base,
                   COUNT(*) AS qtd
            FROM {_DETALHE}
            WHERE competencia = ? AND origem IN ('receita', 'cmv')
            GROUP BY origem, linha_dre, conta_contabil, codigo_compra_ordem,
                     codigo_centro_custo, documento_lancamento, doc_entry_lancamento,
                     doc_entry_nf_atribuicao
        ),
        ids_nf AS (
            SELECT de AS doc_entry FROM d WHERE doc IN ('nf', 'nf_estorno')
            UNION SELECT nf FROM d WHERE nf IS NOT NULL
        ),
        ids_dev AS (
            SELECT DISTINCT de AS doc_entry FROM d WHERE doc IN ('devolucao', 'devolucao_estorno')
        ),
        vnf AS (
            SELECT v.doc_entry, MAX(v.numero_documento) AS numero,
                   MAX(v.codigo_parceiro) AS parceiro
            FROM {_FVENDAS} v
            WHERE v.tipo_documento = 'nf' AND v.doc_entry IN (SELECT doc_entry FROM ids_nf)
            GROUP BY v.doc_entry
        ),
        vdev AS (
            SELECT v.doc_entry, MAX(v.numero_documento) AS numero,
                   MAX(v.codigo_parceiro) AS parceiro
            FROM {_FVENDAS} v
            WHERE v.tipo_documento = 'dev' AND v.doc_entry IN (SELECT doc_entry FROM ids_dev)
            GROUP BY v.doc_entry
        ),
        rnf AS (
            SELECT c.doc_entry, MAX(c.numero_documento) AS numero,
                   MAX(c.codigo_parceiro) AS parceiro
            FROM {_FRECEBER} c
            WHERE c.tipo_documento = 'nf' AND c.doc_entry IN (SELECT doc_entry FROM ids_nf)
            GROUP BY c.doc_entry
        )
        SELECT TOP {LIMITE_DOCUMENTOS}
               d.origem, d.linha_dre, d.conta_contabil, d.co, d.cc, d.doc, d.de, d.nf,
               d.data_doc, d.valor, d.base, d.qtd,
               CASE WHEN d.doc IN ('devolucao', 'devolucao_estorno') THEN dv.numero
                    ELSE COALESCE(nl.numero, rl.numero) END AS numero_doc,
               COALESCE(nn.numero, rn.numero) AS numero_nf,
               COALESCE(p.nome_parceiro,
                        dv.parceiro, nl.parceiro, rl.parceiro, nn.parceiro, rn.parceiro) AS cliente
        FROM d
        LEFT JOIN vnf nl ON d.doc IN ('nf', 'nf_estorno') AND nl.doc_entry = d.de
        LEFT JOIN rnf rl ON d.doc IN ('nf', 'nf_estorno') AND rl.doc_entry = d.de
        LEFT JOIN vdev dv ON d.doc IN ('devolucao', 'devolucao_estorno') AND dv.doc_entry = d.de
        LEFT JOIN vnf nn ON nn.doc_entry = d.nf
        LEFT JOIN rnf rn ON rn.doc_entry = d.nf
        LEFT JOIN {_DIMPARC} p
            ON p.codigo_parceiro = COALESCE(dv.parceiro, nl.parceiro, rl.parceiro,
                                            nn.parceiro, rn.parceiro)
        ORDER BY ABS(d.valor) DESC""", (ini,))


def _q_documentos_despesa(ini: date) -> List[Dict[str, Any]]:
    """Despesa por conta × CO × CC × documento (NF de entrada, esboço ou
    lançamento manual; na NF repartida pelo vencimento, por parcela), a
    bonificação lançada na conta (o lançamento manual) e as deduções lançadas
    pelo financeiro (a NF de entrada da guia ou o lançamento manual)."""
    return _linhas(f"""
        SELECT TOP {LIMITE_DOCUMENTOS}
               linha_dre, conta_contabil,
               codigo_compra_ordem AS co, codigo_centro_custo AS cc,
               tipo_documento, doc_entry_documento, id_transacao, numero_parcela,
               MAX(numero_documento) AS numero, MAX(nome_parceiro) AS parceiro,
               MIN(data_documento) AS data_doc, MAX(qtd_parcelas_documento) AS qtd_parcelas,
               MAX(COALESCE(detalhe_linha, historico)) AS texto,
               SUM(valor) AS valor, COUNT(*) AS qtd
        FROM {_DETALHE}
        WHERE competencia = ? AND origem IN ('despesa', 'bonificacao', 'deducao')
        GROUP BY linha_dre, conta_contabil, codigo_compra_ordem, codigo_centro_custo,
                 tipo_documento, doc_entry_documento, id_transacao, numero_parcela
        ORDER BY ABS(SUM(valor)) DESC""", (ini,))


def _q_rateios(mes: int) -> List[Dict[str, Any]]:
    """As linhas de rateio do mês que entram na DRE (situacao = 'atribuida', regra
    do dbt). A fato só tem o MÊS, sem ano: o rateio de um mês vale para esse mês
    em qualquer ano."""
    return _linhas(f"""
        SELECT tipo_rateio, codigo_rateio, nome_rateio,
               codigo_compra_ordem AS co, nome_compra_ordem AS nome_co,
               codigo_centro_custo AS cc, nome_centro_custo AS nome_cc,
               valor
        FROM {_RATEIOS}
        WHERE mes_competencia = ? AND situacao = 'atribuida'
        ORDER BY tipo_rateio, valor DESC, codigo_rateio""", (mes,))


# ── Árvore do demonstrativo ───────────────────────────────────────────────────
def _arvore(matriz: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Blocos > gaveta (N2) > subgrupo (N3) > conta, na ordem do plano. Devolve
    (blocos, contas em ordem de exibição, avisos). Cada conta ganha o índice `k`
    que a ilha usa."""
    avisos: List[str] = []
    contas: Dict[Tuple[str, str], Dict[str, Any]] = {}
    subgrupos_rotulo: Dict[str, str] = {}
    for r in matriz:
        cod_n3, _ = _rotulo_gaveta(r["gaveta_subgrupo"])
        if cod_n3 and cod_n3 not in subgrupos_rotulo:
            subgrupos_rotulo[cod_n3] = r["gaveta_subgrupo"]
        chave = (r["linha_dre"], r["conta_contabil"])
        if chave not in contas:
            contas[chave] = {
                "grupo": r["grupo_dre"], "linha": r["linha_dre"],
                "ordem": r["ordem_linha_dre"], "conta": r["conta_contabil"],
                "nome": r["nome_conta"] or r["conta_contabil"],
                "conta_razao": r["conta_razao"],
                "estimativa": r["eh_estimativa"] == "sim",
                "gaveta": r["gaveta_grupo"], "subgrupo": r["gaveta_subgrupo"],
            }

    grupos_conhecidos = {b["grupo"] for b in _BLOCOS if "grupo" in b}
    desconhecidos = sorted({c["grupo"] for c in contas.values()} - grupos_conhecidos)
    if desconhecidos:
        avisos.append("grupo da DRE sem bloco no relatório (entra só no resultado): "
                      + ", ".join(desconhecidos))

    blocos: List[Dict[str, Any]] = []
    ordem_contas: List[Dict[str, Any]] = []
    n2_id = n3_id = 0
    for b in _BLOCOS:
        if "subtotal" in b:
            blocos.append({"tipo": "subtotal", "id": b["id"], "rotulo": b["subtotal"]})
            continue
        do_bloco = sorted((c for c in contas.values() if c["grupo"] == b.get("grupo")),
                         key=lambda c: (c["ordem"] or 0, c["conta"]))
        bloco = {"tipo": "bloco", "id": b["id"], "rotulo": b["rotulo"],
                 "chip": b.get("chip"), "despesa": b.get("despesa", False), "gavetas": [],
                 "rateios": b.get("rateios", False), "tipos": []}
        gavetas: Dict[str, Dict[str, Any]] = {}
        for c in do_bloco:
            cod_n3 = _CONTA_PARA_SUBGRUPO.get(c["conta"])
            sub_txt = subgrupos_rotulo.get(cod_n3, c["subgrupo"]) if cod_n3 else c["subgrupo"]
            cod2, nome2 = _rotulo_gaveta(c["gaveta"])
            cod3, nome3 = _rotulo_gaveta(sub_txt)
            g = gavetas.get(cod2)
            if g is None:
                n2_id += 1
                g = gavetas[cod2] = {"id": f"n2_{n2_id}", "codigo": cod2, "nome": nome2,
                                     "subgrupos": {}}
            s = g["subgrupos"].get(cod3)
            if s is None:
                n3_id += 1
                s = g["subgrupos"][cod3] = {"id": f"n3_{n3_id}", "codigo": cod3,
                                            "nome": nome3, "contas": []}
            c["n2"], c["n3"], c["bloco"] = g["id"], s["id"], b["id"]
            s["contas"].append(c)
        for cod2 in sorted(gavetas):
            g = gavetas[cod2]
            subs = [g["subgrupos"][k] for k in sorted(g["subgrupos"])]
            for s in subs:
                s["contas"].sort(key=lambda c: (c["ordem"] or 0, c["conta"]))
                for c in s["contas"]:
                    c["k"] = len(ordem_contas)
                    ordem_contas.append(c)
            g["subgrupos"] = subs
            bloco["gavetas"].append(g)
        blocos.append(bloco)
    return blocos, ordem_contas, avisos


def _anexar_rateios(blocos: List[Dict[str, Any]], contas: List[Dict[str, Any]],
                    rateios: List[Dict[str, Any]]) -> None:
    """Preenche o bloco de rateios com um nó por tipo de rateio (na ordem em que
    vieram: alfabética). Cada tipo entra em `contas` como uma conta sem código
    (linha 'rateio'): a soma, os filtros e a lista de linhas seguem o mesmo caminho
    das contas da DRE. Mês sem rateio deixa o bloco vazio."""
    bloco = next(b for b in blocos if b["tipo"] == "bloco" and b["id"] == _BLOCO_RATEIOS)
    for r in rateios:
        tipo = r["tipo_rateio"]
        if any(c["conta"] == tipo for c in bloco["tipos"]):
            continue
        c = {"grupo": None, "linha": _LINHA_RATEIO, "ordem": None, "conta": tipo, "nome": tipo,
             "conta_razao": None, "estimativa": False, "gaveta": None, "subgrupo": None,
             # n2 e n3 não têm elemento na página: o tipo fica direto abaixo do bloco
             "n2": "n2_rat", "n3": "n3_rat", "bloco": _BLOCO_RATEIOS, "k": len(contas)}
        contas.append(c)
        bloco["tipos"].append(c)


# ── Somas (as mesmas do JavaScript da página, sobre todas as células) ────────
def _somar(contas: List[Dict[str, Any]], celulas: List[List[Any]]) -> Dict[str, float]:
    """id → valor para conta (k<n>), subgrupo, gaveta, bloco e subtotal, e as
    medidas dos tiles. celulas = [k, co, cc, valor, base]."""
    v: Dict[str, float] = {}
    base_cmv = rb_canc = 0.0
    for k, _co, _cc, valor, base in celulas:
        c = contas[k]
        for chave in (f"k{k}", c["n3"], c["n2"], f"b_{c['bloco']}"):
            v[chave] = v.get(chave, 0.0) + valor
        if c["linha"] == "cmv":
            base_cmv += base
        if c["linha"] in ("receita_bruta", "cancelamento"):
            rb_canc += valor
        if c["linha"] == "receita_bonificacao":
            v["base_bonificacao"] = v.get("base_bonificacao", 0.0) + base
    for b in _BLOCOS:
        if "subtotal" in b:
            v[f"s_{b['id']}"] = sum(v.get(f"b_{x}", 0.0) for x in b["soma"])
    v["despesa"] = sum(v.get(f"b_{x}", 0.0) for x in _BLOCOS_DESPESA)
    v["cobertura_cmv"] = (base_cmv / rb_canc * 100) if rb_canc > TOLERANCIA else None
    v["base_cmv"] = base_cmv
    v["receita_bruta_cancelamento"] = rb_canc
    return v


def _resumo_por(eixo: int, opcoes: List[List[str]], contas: List[Dict[str, Any]],
                celulas: List[List[Any]]) -> List[Dict[str, Any]]:
    """Receita líquida, lucro bruto, despesa e resultado por opção do eixo
    (1 = CO, 2 = CC), só as opções com algum valor."""
    acc: Dict[int, Dict[str, float]] = {}
    for cel in celulas:
        k, valor = cel[0], cel[3]
        bloco = contas[k]["bloco"]
        a = acc.setdefault(cel[eixo], {"rl": 0.0, "lb": 0.0, "despesa": 0.0, "rp": 0.0})
        if bloco in _SOMA["rl"]:
            a["rl"] += valor
        if bloco in _SOMA["lb"]:
            a["lb"] += valor
        if bloco in _BLOCOS_DESPESA:
            a["despesa"] += valor
        a["rp"] += valor
    saida = []
    for i, a in acc.items():
        if all(abs(x) < TOLERANCIA for x in a.values()):
            continue
        saida.append({"codigo": opcoes[i][0], "nome": opcoes[i][1],
                      "receita_liquida": a["rl"], "lucro_bruto": a["lb"],
                      "despesa": a["despesa"], "resultado": a["rp"]})
    saida.sort(key=lambda r: (-abs(r["receita_liquida"]), -abs(r["resultado"]), r["codigo"]))
    return saida


# ── Contexto ──────────────────────────────────────────────────────────────────
def _opcoes(matriz: List[Dict[str, Any]], cod: str, nome: str, sem: str, sem_nome: str) -> List[List[str]]:
    vistos: Dict[str, str] = {}
    for r in matriz:
        c = r[cod]
        if c not in vistos or not vistos[c]:
            vistos[c] = r[nome] or ""
    ordem = sorted((c for c in vistos if c != sem), key=lambda c: c)
    if sem in vistos:
        ordem.append(sem)
    return [[c, vistos[c] or (sem_nome if c == sem else c)] for c in ordem]


def montar_contexto(per: Dict[str, Any]) -> Dict[str, Any]:
    """O contexto do template e do retorno da tool. ValueError quando o mês não
    tem linha na fato."""
    ini = per["ini"]
    matriz = _q_matriz(ini)
    if not matriz:
        raise ValueError(f"A DRE de {per['mes']} não tem nenhuma linha na fato_dre_lojas "
                         "(mês sem lançamento ou ainda não construído).")

    blocos, contas, avisos = _arvore(matriz)
    rateios = _q_rateios(ini.month)
    _anexar_rateios(blocos, contas, rateios)
    idx_conta = {(c["linha"], c["conta"]): c["k"] for c in contas}

    # as opções dos filtros cobrem também a CO e o CC que só aparecem no rateio
    unidades = matriz + [{"codigo_compra_ordem": r["co"], "nome_compra_ordem": r["nome_co"],
                          "codigo_centro_custo": r["cc"], "nome_centro_custo": r["nome_cc"]}
                         for r in rateios]
    op_co = _opcoes(unidades, "codigo_compra_ordem", "nome_compra_ordem", "SEM_CO", "sem compra ordem")
    op_cc = _opcoes(unidades, "codigo_centro_custo", "nome_centro_custo", "SEM_CC", "sem centro de custo")
    i_co = {c[0]: i for i, c in enumerate(op_co)}
    i_cc = {c[0]: i for i, c in enumerate(op_cc)}

    celulas: List[List[Any]] = []
    for r in matriz:
        valor, base = _f0(r["valor"]), _f0(r["base"])
        if abs(valor) < 0.0005 and abs(base) < 0.0005:
            continue
        celulas.append([idx_conta[(r["linha_dre"], r["conta_contabil"])],
                        i_co[r["codigo_compra_ordem"]], i_cc[r["codigo_centro_custo"]],
                        round(valor, 2), round(base, 2)])
    # rateios: uma célula por tipo × CO × CC, com o sinal de despesa (a fato traz o
    # valor positivo)
    cel_rateio: Dict[Tuple[int, int, int], float] = {}
    for r in rateios:
        chave = (idx_conta[(_LINHA_RATEIO, r["tipo_rateio"])], i_co[r["co"]], i_cc[r["cc"]])
        cel_rateio[chave] = cel_rateio.get(chave, 0.0) - _f0(r["valor"])
    for (k, co, cc), valor in cel_rateio.items():
        if abs(valor) >= 0.0005:
            celulas.append([k, co, cc, round(valor, 2), 0])

    # documentos: [k, co, cc, valor, rótulo, data, nota, base] (base só no CMV: a
    # receita das linhas de nota com margem)
    documentos: List[List[Any]] = []
    sem_par: Dict[str, int] = {}
    linhas_rec = _q_documentos_receita(ini)
    # as deduções lançadas pelo financeiro têm documento no detalhe desde o piso da receita
    linhas_desp = _q_documentos_despesa(ini)
    for r in linhas_rec:
        k = idx_conta.get((r["linha_dre"], r["conta_contabil"]))
        if k is None or r["co"] not in i_co or r["cc"] not in i_cc:
            sem_par[r["conta_contabil"]] = sem_par.get(r["conta_contabil"], 0) + 1
            continue
        tipo = _TIPO_RECEITA.get(r["doc"], r["doc"] or "documento")
        num = r["numero_doc"] if r["numero_doc"] is not None else r["de"]
        rotulo = f"{tipo} {num}"
        if r["doc"] != "nf" and r["numero_nf"] is not None and r["numero_nf"] != num:
            rotulo += f" (NF {r['numero_nf']})"
        if r["cliente"]:
            rotulo += f" · {r['cliente']}"
        base = round(_f0(r["base"]), 2) if r["origem"] == "cmv" else 0
        documentos.append([k, i_co[r["co"]], i_cc[r["cc"]], round(_f0(r["valor"]), 2),
                           rotulo, _data_curta(r["data_doc"]), "", base])
    for r in linhas_desp:
        k = idx_conta.get((r["linha_dre"], r["conta_contabil"]))
        if k is None or r["co"] not in i_co or r["cc"] not in i_cc:
            sem_par[r["conta_contabil"]] = sem_par.get(r["conta_contabil"], 0) + 1
            continue
        tipo = _TIPO_DESPESA.get(r["tipo_documento"], r["tipo_documento"] or "documento")
        rotulo = f"{tipo} {r['numero']}" if r["numero"] is not None else tipo
        if r["parceiro"]:
            rotulo += f" · {r['parceiro']}"
        notas = []
        if r["numero_parcela"] is not None and r["numero_parcela"] > 0:
            notas.append(f"parcela {r['numero_parcela']}/{r['qtd_parcelas'] or '?'}")
        if r["texto"]:
            t = " ".join(str(r["texto"]).split())
            notas.append(t[:140] + ("…" if len(t) > 140 else ""))
        documentos.append([k, i_co[r["co"]], i_cc[r["cc"]], round(_f0(r["valor"]), 2),
                           rotulo, _data_curta(r["data_doc"]), " · ".join(notas), 0])
    qtd_documentos = len(documentos)
    # as linhas de rateio usam a mesma lista dos documentos: o rótulo é o nome do
    # rateio, sem data (a tabela do SAP não tem) e sem nota
    for r in rateios:
        documentos.append([idx_conta[(_LINHA_RATEIO, r["tipo_rateio"])], i_co[r["co"]], i_cc[r["cc"]],
                           round(-_f0(r["valor"]), 2), r["nome_rateio"] or r["codigo_rateio"],
                           "", "", 0])
    if sem_par:
        avisos.append("documentos sem célula na DRE (não exibidos): "
                      + ", ".join(f"{c} ({n})" for c, n in sorted(sem_par.items())))
    if len(linhas_rec) >= LIMITE_DOCUMENTOS or len(linhas_desp) >= LIMITE_DOCUMENTOS:
        avisos.append(f"o detalhe passou de {LIMITE_DOCUMENTOS} documentos: a lista de "
                      "documentos está cortada (os valores da DRE não)")

    v = _somar(contas, celulas)
    for c in contas:
        c["valor"] = v.get(f"k{c['k']}", 0.0)
        c["docs"] = not (c["linha"] == "receita_bonificacao" and c["estimativa"])
    for b in blocos:
        if b["tipo"] == "subtotal":
            b["valor"] = v.get(f"s_{b['id']}", 0.0)
            continue
        b["valor"] = v.get(f"b_{b['id']}", 0.0)
        for g in b["gavetas"]:
            g["valor"] = v.get(g["id"], 0.0)
            for s in g["subgrupos"]:
                s["valor"] = v.get(s["id"], 0.0)

    if per["futuro"]:
        avisos.insert(0, "mês futuro: a DRE só tem as parcelas a vencer das notas de entrada "
                         "repartidas pelo vencimento — não é previsão")
    elif per["corrente"]:
        avisos.insert(0, "mês corrente: parcial, com os dados da reconstrução das 06:00")
    if not per["tem_despesa"]:
        avisos.append(f"a despesa da DRE começa em {PISO_DESPESA:%m/%Y}: este mês só tem "
                      "receita e CMV")

    resumo_co = _resumo_por(1, op_co, contas, celulas)
    resumo_cc = _resumo_por(2, op_cc, contas, celulas)
    totais = {
        "receita_bruta": sum(c["valor"] for c in contas if c["linha"] == "receita_bruta"),
        "cancelamento": sum(c["valor"] for c in contas if c["linha"] == "cancelamento"),
        "devolucao": sum(c["valor"] for c in contas if c["linha"] == "devolucao"),
        "estorno_receita": sum(c["valor"] for c in contas if c["linha"] == "estorno_receita"),
        "imposto_sobre_venda": sum(c["valor"] for c in contas
                                   if c["linha"] == "imposto_sobre_venda"),
        "receita_frete": sum(c["valor"] for c in contas if c["linha"] == "receita_frete"),
        "receita_bonificacao": sum(c["valor"] for c in contas
                                   if c["linha"] == "receita_bonificacao"),
        "receita_liquida": v.get("s_rl", 0.0),
        "cmv": v.get("b_cmv", 0.0),
        "outras_receitas_operacionais": v.get("b_outras_rec", 0.0),
        "lucro_bruto": v.get("s_lb", 0.0),
        "custos_diretos": v.get("b_custos", 0.0),
        "despesas_operacionais": v.get("b_despesas", 0.0),
        "outras_despesas": v.get("b_outras_desp", 0.0),
        "rateios": v.get("b_rateios", 0.0),
        "despesa_total": v.get("despesa", 0.0),
        "resultado": v.get("s_rp", 0.0),
    }

    ilha = {
        "co": op_co, "cc": op_cc,
        "contas": [[c["n3"], c["n2"], c["bloco"], c["linha"], 1 if c["estimativa"] else 0]
                   for c in contas],
        "blocos": [{"id": b["id"], "soma": b.get("soma")} for b in _BLOCOS],
        "despesa": _BLOCOS_DESPESA,
        "cel": celulas,
        "doc": documentos,
    }
    return {
        "per": per,
        "gerado_em": datetime.now(),
        "avisos": avisos,
        "blocos": blocos,
        "totais": totais,
        "margem_bruta": (totais["lucro_bruto"] / totais["receita_liquida"] * 100
                         if totais["receita_liquida"] > TOLERANCIA else None),
        "cobertura_cmv": {"pct": v["cobertura_cmv"], "base": v["base_cmv"],
                          "denominador": v["receita_bruta_cancelamento"]},
        "bonificacao_estimada": any(c["linha"] == "receita_bonificacao" and c["estimativa"]
                                    for c in contas),
        "resumo_co": resumo_co,
        "resumo_cc": resumo_cc,
        "opcoes_co": op_co,
        "opcoes_cc": op_cc,
        "qtd_documentos": qtd_documentos,
        # "</" escapado: a ilha vai dentro de <script type="application/json">
        "ilha_json": json.dumps(ilha, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"),
    }
