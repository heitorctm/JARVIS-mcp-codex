#!/usr/bin/env python3
"""Camada de DADOS do relatório de comissões — queries + contexto.

Toda a informação do relatório sai daqui: queries parametrizadas (`?`) sobre a
mart_vendas.fato_comissoes (v2 — regime de caixa por EVENTOS DATADOS), os espelhos
mart de auditoria (mart_vendas.wide_comissao_clawback, mart_comum.dim_comissao_taxa),
a fato_baixas_contas_a_receber (baixas que NÃO comissionam) e as dims de nome.
Tudo em mart_* — a tool não lê schema int (GRANT por SCHEMA sobrevive ao rebuild).
O template `comissoes.html.j2` consome o dict devolvido por `montar_contexto()`
— nenhuma decisão visual mora aqui.

Semântica canônica (ver docs do DW / schema.yml da fato_comissoes):
- corte de período SEMPRE por `data_evento` (competência de CAIXA — nunca data da NF);
- `valor_evento` repete em cada linha da NF do MESMO evento — somar 1x por evento
  (grão do evento: tipo_evento × origem × doc_entry_origem × sequencia_origem × doc_entry);
- `fracao_linha` e `percentual_comissao` são taxas — nunca somar; `percentual_comissao`
  já vem como fração (0.02 = 2%) — exibir ×100;
- `base_comissao` e `valor_comissao` são os somáveis (Σ base por evento = valor_evento,
  invariante testado no dbt); o total oficial = Σ dos valores arredondados por linha;
- NF cancelada NÃO é filtrada (o desfazimento entra como evento negativo datado);
- intercompany FICA FORA (decisão de 06/10/2026): a fato só MARCA (`eh_intercompany`
  'sim'/'nao' — cláusula do faturamento: grupo 111, exceto filial 9, exceto o override
  documento_aparecer_bi) e esta camada FILTRA 'nao' em TODA consulta à fato — inclusive o
  roster por loja, o EXISTS dos homônimos e o resumo do escopo, senão capa, resumo e seções
  divergem no mesmo documento de pagamento. O relatório não mede nem mostra o que foi
  excluído e não tem parâmetro para incluí-lo (D5);
- baixa com atribuicao_meio='sem_dinheiro' (NC aplicada/acerto) NÃO é dinheiro e
  não comissiona — exibida como contexto ("o que não entra").
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from core.db import execute_query
from relatorios import graficos
from relatorios.render import moeda

# ── Constantes do relatório ───────────────────────────────────────────────────
# Piso do regime (var comissao_data_inicio do dbt): não existe comissão anterior.
PISO_REGIME = date(2026, 6, 1)

# Teto de NFs detalhadas por vendedor (o detalhe é colapsável, mas o HTML tem
# limite de tamanho). KPIs e composições NUNCA saem da lista truncada.
LIMITE_NFS_DETALHE = 300
LIMITE_NAO_COMISSIONAVEIS = 500

# Ordem canônica de exibição dos tipos de evento (positivos antes dos negativos).
ORDEM_TIPOS = [
    "recebimento_dinheiro",
    "aplicacao_em_conta",
    "aplicacao_adiantamento",
    "reversao_clawback",
    "cancelamento_recebimento",
    "cancelamento_aplicacao",
    "clawback_devolucao",
]
EVENTOS_POSITIVOS = {
    "recebimento_dinheiro", "aplicacao_em_conta",
    "aplicacao_adiantamento", "reversao_clawback",
}
ROTULOS_EVENTO = {
    "recebimento_dinheiro": "recebimento em dinheiro",
    "aplicacao_em_conta": "aplicação de pagamento em conta",
    "aplicacao_adiantamento": "aplicação de adiantamento",
    "reversao_clawback": "reversão de clawback (NC cancelada)",
    "cancelamento_recebimento": "cancelamento de recebimento",
    "cancelamento_aplicacao": "estorno de aplicação",
    "clawback_devolucao": "clawback de devolução",
}
ROTULOS_EVENTO_CURTO = {
    "recebimento_dinheiro": "dinheiro",
    "aplicacao_em_conta": "aplic. em conta",
    "aplicacao_adiantamento": "adiantamento",
    "reversao_clawback": "reversão NC",
    "cancelamento_recebimento": "canc. recibo",
    "cancelamento_aplicacao": "canc. aplicação",
    "clawback_devolucao": "clawback devol.",
}
ROTULOS_ORIGEM = {"rct2": "recibo", "itr1": "encontro", "rin1": "NC"}
CORES_CANAL = {"varejo": "var(--accent)", "atacado": "var(--ag0)"}

_MESES_PT = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
             "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

_FATO = "mart_vendas.fato_comissoes"
# Espelhos mart dos tijolos de comissão (o relatório lê só de mart_*: o usuário read-only
# enxerga mart por GRANT de SCHEMA, que sobrevive ao rebuild do dbt — o GRANT por objeto no
# int sumia a cada DROP+CREATE). wide_comissao_clawback e dim_comissao_taxa são espelhos 1:1.
_CLAW = "mart_vendas.wide_comissao_clawback"
_TAXAS = "mart_comum.dim_comissao_taxa"
_BAIXAS = "mart_financeiro.fato_baixas_contas_a_receber"
# Intercompany FORA da comissão (06/10/2026): a fato só MARCA (`eh_intercompany`), esta
# camada FILTRA — venda a empresa do grupo não é venda e não comissiona. Literal fixo, sem
# `?`: não altera a contagem nem a ordem dos params de nenhuma consulta. `= 'nao'` e não
# `<> 'sim'`: valor fora do contrato da marca (not_null + accepted_values no dbt) fica de
# fora do pagamento em vez de entrar nele. A regra (grupo 111, exceto filial 9, exceto o override documento_aparecer_bi)
# vive na macro predicado_intercompany_nf do dbt e NUNCA é hard-codada aqui.
_SEM_IC = "eh_intercompany = 'nao'"
_SEM_IC_F = "f.eh_intercompany = 'nao'"
# Predicado padrão por vendedor × competência × fora de intercompany (params: cod, ini, fim).
_WV = f"codigo_funcionario=? AND data_evento>=? AND data_evento<? AND {_SEM_IC}"
# Idem com alias `f.` (queries com join em dims e TODA subconsulta: o alias impede que
# `eh_intercompany` — que `_BAIXAS` também tem, com a definição do financeiro, 111 e 119 —
# ligue em silêncio à tabela EXTERNA se a fato algum dia não tiver a coluna).
_WV_F = f"f.codigo_funcionario=? AND f.data_evento>=? AND f.data_evento<? AND {_SEM_IC_F}"
# Chave do GRÃO DE EVENTO (valor_evento repete por linha — distinct sobre isto).
_CHAVE_EVENTO = "CONCAT(tipo_evento,'|',origem_evento,'|',doc_entry_origem,'|',sequencia_origem,'|',doc_entry)"
# Lista SQL dos tipos POSITIVOS (créditos/abatimentos dos KPIs são por TIPO de
# evento — o subtítulo do tile promete "cancelamentos, estornos e clawbacks",
# não "linhas de sinal negativo"; linha negativa em evento positivo fica no lado +).
_SQL_TIPOS_POSITIVOS = "(" + ",".join(f"'{t}'" for t in sorted(EVENTOS_POSITIVOS)) + ")"


# ── Normalização de linhas do banco ──────────────────────────────────────────
def _norm(v: Any) -> Any:
    """Decimal -> float (pyodbc devolve DECIMAL como Decimal; a geometria usa float)."""
    return float(v) if isinstance(v, Decimal) else v


def _linhas(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return [{k: _norm(v) for k, v in r.items()} for r in execute_query(sql, params)]


def _f0(v: Any) -> float:
    return float(v) if v is not None else 0.0


def _taxa_pct(v: Any) -> str:
    """Fração da fato (0.02) -> '2%' / '0,75%' (sem zeros mortos)."""
    s = f"{_f0(v) * 100:.2f}".rstrip("0").rstrip(".")
    return s.replace(".", ",") + "%"


# ── Competência ───────────────────────────────────────────────────────────────
def parse_competencia(texto: str) -> Dict[str, Any]:
    """'MM/AAAA' (ou 'AAAA-MM'; vazio = mês corrente) -> dict da competência.

    Levanta ValueError com mensagem de agente para formato inválido, competência
    anterior ao piso do regime (06/2026) ou futura.
    """
    t = (texto or "").strip()
    hoje = date.today()
    if not t:
        ini = hoje.replace(day=1)
    else:
        m = re.fullmatch(r"(\d{2})/(\d{4})", t)
        if m:
            mes, ano = int(m.group(1)), int(m.group(2))
        else:
            m = re.fullmatch(r"(\d{4})-(\d{2})", t)
            if not m:
                raise ValueError(
                    f"Competência '{t}' inválida — use 'MM/AAAA' (ex.: '07/2026')."
                )
            ano, mes = int(m.group(1)), int(m.group(2))
        if not 1 <= mes <= 12:
            raise ValueError(f"Competência '{t}' inválida — mês deve ser 01..12.")
        ini = date(ano, mes, 1)
    if ini < PISO_REGIME:
        raise ValueError(
            f"O regime de comissão por eventos começa em {PISO_REGIME:%m/%Y} — "
            f"não existe comissão apurada antes disso (competência pedida: {ini:%m/%Y})."
        )
    if ini > hoje:
        raise ValueError(f"Competência {ini:%m/%Y} é futura — nada a apurar.")
    fim = (ini + timedelta(days=32)).replace(day=1)
    corrente = fim > hoje
    return {
        "ini": ini,
        "fim": fim,
        "mes": f"{ini:%m/%Y}",
        "rotulo": f"{_MESES_PT[ini.month - 1]}/{ini.year}",
        "corrente": corrente,
        "posicao_ate": hoje if corrente else fim - timedelta(days=1),
    }


# ── Resolução de vendedores e loja ───────────────────────────────────────────
def _resolver_loja(termo: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Código exato ou nome LIKE na dim_loja. -> (loja, pendencia)."""
    exato = _linhas(
        """SELECT codigo_loja, nome_loja FROM mart_comum.dim_loja
           WHERE UPPER(codigo_loja) = UPPER(?)""", (termo,))
    candidatos = exato or _linhas(
        """SELECT TOP 8 codigo_loja, nome_loja FROM mart_comum.dim_loja
           WHERE nome_loja LIKE ? ORDER BY nome_loja""", (f"%{termo.lower()}%",))
    if len(candidatos) == 1:
        return candidatos[0], None
    return None, {
        "termo": termo,
        "motivo": ("nenhuma loja encontrada" if not candidatos
                   else f"{len(candidatos)} lojas candidatas — peça para escolher"),
        "candidatos": [{"codigo_loja": c["codigo_loja"], "nome_loja": c["nome_loja"]}
                       for c in candidatos],
    }


def _q_vendedores_da_loja(codigo_loja: str, ini: date, fim: date) -> List[Dict[str, Any]]:
    """Vendedores COM evento de comissão na loja (loja da NF) na competência,
    fora intercompany (quem só vendeu a empresa do grupo não tem comissão a
    relatar), do maior para o menor em comissão."""
    return _linhas(f"""
        SELECT f.codigo_funcionario,
               MAX(fu.nome_funcionario) AS nome_funcionario,
               MAX(fu.nome_completo_sap) AS nome_completo_sap,
               MAX(fu.nome_loja_atual) AS nome_loja_atual
        FROM {_FATO} f
        LEFT JOIN mart_comum.dim_funcionario fu
               ON fu.codigo_funcionario = f.codigo_funcionario
        WHERE f.codigo_loja=? AND f.data_evento>=? AND f.data_evento<?
          AND f.codigo_funcionario IS NOT NULL
          AND {_SEM_IC_F}
        GROUP BY f.codigo_funcionario
        ORDER BY SUM(f.valor_comissao) DESC""", (codigo_loja, ini, fim))


def resolver_vendedores(
    entrada: str, loja: str, ini: date, fim: date,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Resolve `vendedores` (códigos/nomes) e/ou `loja` em vendedores da
    dim_funcionario. Retorna (resolvidos, pendencias, loja_resolvida).

    - os termos EXPLÍCITOS de `vendedores` vêm PRIMEIRO na lista (o corte de
      teto da tool nunca derruba quem foi pedido nominalmente); a expansão da
      loja preenche depois, em ordem de comissão;
    - loja expande para TODOS os vendedores com evento na competência naquela
      loja (loja da NF na fato — não a loja cadastral do vendedor), FORA
      intercompany: quem só vendeu a empresa do grupo não tem comissão a
      relatar e não entra no time (o vendedor pedido por código ou nome é resolvido
      pelo cadastro, com ou sem comissão a relatar);
    - código numérico exato vence; nome faz LIKE no CADASTRO INTEIRO (nome
      curto e nome completo) — ambiguidade cadastral SEMPRE vira pendência,
      mesmo que só um homônimo tenha evento no mês (relatório de comissão é
      documento de pagamento; a flag `tem_eventos` dos candidatos orienta a
      escolha, nunca decide sozinha);
    - nome_funcionario NÃO é único (homônimos) — a desambiguação usa o
      nome_completo_sap dos candidatos; 0 ou 2+ matches viram pendência.
    """
    resolvidos: List[Dict[str, Any]] = []
    pendencias: List[Dict[str, Any]] = []
    loja_ctx: Optional[Dict[str, Any]] = None
    vistos: set = set()

    termos = [t.strip() for t in (entrada or "").replace(";", ",").split(",") if t.strip()]
    for termo in termos:
        if termo.isdigit():
            candidatos = _linhas(
                """SELECT codigo_funcionario, nome_funcionario, nome_completo_sap,
                          nome_loja_atual, CAST('sim' AS varchar(3)) AS tem_eventos
                   FROM mart_comum.dim_funcionario WHERE codigo_funcionario = ?""",
                (int(termo),))
        else:
            like = f"%{termo.lower()}%"
            # LIKE no cadastro INTEIRO: o EXISTS entra só como flag/ordenação
            # (quem tem evento a relatar primeiro — fora intercompany, como o
            # relatório), NUNCA como filtro — filtrar mascararia homônimo sem
            # evento e o relatório sairia para a pessoa errada.
            candidatos = _linhas(f"""
                SELECT TOP 8 fu.codigo_funcionario, fu.nome_funcionario,
                       fu.nome_completo_sap, fu.nome_loja_atual,
                       CASE WHEN EXISTS (SELECT 1 FROM {_FATO} f
                                         WHERE f.codigo_funcionario = fu.codigo_funcionario
                                           AND f.data_evento>=? AND f.data_evento<?
                                           AND {_SEM_IC_F})
                            THEN 'sim' ELSE 'nao' END AS tem_eventos
                FROM mart_comum.dim_funcionario fu
                WHERE fu.nome_funcionario LIKE ? OR fu.nome_completo_sap LIKE ?
                ORDER BY tem_eventos DESC, fu.nome_funcionario""", (ini, fim, like, like))
        if len(candidatos) == 1:
            c = candidatos[0]
            if c["codigo_funcionario"] not in vistos:
                vistos.add(c["codigo_funcionario"])
                resolvidos.append(c)
        else:
            pendencias.append({
                "termo": termo,
                "motivo": ("nenhum vendedor encontrado" if not candidatos
                           else f"{len(candidatos)} candidatos — peça para escolher"),
                "candidatos": [
                    {"codigo_funcionario": c["codigo_funcionario"],
                     "nome_completo_sap": c["nome_completo_sap"],
                     "nome_loja_atual": c["nome_loja_atual"],
                     "tem_eventos_na_competencia": c.get("tem_eventos", "nao")}
                    for c in candidatos
                ],
            })

    if loja and loja.strip():
        loja_ctx, pend = _resolver_loja(loja.strip())
        if pend:
            pendencias.append(pend)
        else:
            for r in _q_vendedores_da_loja(loja_ctx["codigo_loja"], ini, fim):
                if r["codigo_funcionario"] not in vistos:
                    vistos.add(r["codigo_funcionario"])
                    resolvidos.append(r)
    return resolvidos, pendencias, loja_ctx


# ── Queries por vendedor (todas com params (cod, ini, fim)) ──────────────────
def _q_kpis(p: tuple) -> Dict[str, Any]:
    """Agregados-manchete do vendedor — NUNCA saem de lista truncada."""
    return _linhas(f"""
        SELECT COALESCE(SUM(valor_comissao), 0) AS comissao_liquida,
               COALESCE(SUM(CASE WHEN tipo_evento IN {_SQL_TIPOS_POSITIVOS}
                                 THEN valor_comissao ELSE 0 END), 0) AS comissao_positiva,
               COALESCE(SUM(CASE WHEN tipo_evento NOT IN {_SQL_TIPOS_POSITIVOS}
                                 THEN valor_comissao ELSE 0 END), 0) AS comissao_negativa,
               COALESCE(SUM(base_comissao), 0) AS base_liquida,
               COUNT(DISTINCT doc_entry) AS qtd_nfs,
               COUNT(DISTINCT {_CHAVE_EVENTO}) AS qtd_eventos,
               COUNT(DISTINCT codigo_parceiro) AS qtd_clientes,
               COALESCE(SUM(CASE WHEN (eh_sem_taxa='sim' OR eh_canal_indefinido='sim')
                                  AND base_comissao > 0 THEN base_comissao ELSE 0 END), 0) AS base_taxa_zero,
               SUM(CASE WHEN eh_sem_taxa='sim' THEN 1 ELSE 0 END) AS linhas_sem_taxa,
               SUM(CASE WHEN eh_canal_indefinido='sim' THEN 1 ELSE 0 END) AS linhas_canal_indefinido,
               SUM(CASE WHEN eh_data_futura='sim' THEN 1 ELSE 0 END) AS linhas_data_futura
        FROM {_FATO} WHERE {_WV}""", p)[0]


def _q_por_tipo(p: tuple) -> List[Dict[str, Any]]:
    """Composição por tipo de evento: qtd/valor no grão de EVENTO (1x por evento)
    + base/comissão no grão de linha (somáveis)."""
    eventos = _linhas(f"""
        SELECT tipo_evento, COUNT(*) AS qtd_eventos, SUM(valor_evento) AS valor_eventos
        FROM (SELECT DISTINCT tipo_evento, origem_evento, doc_entry_origem,
                     sequencia_origem, doc_entry, valor_evento
              FROM {_FATO} WHERE {_WV}) e
        GROUP BY tipo_evento""", p)
    somas = _linhas(f"""
        SELECT tipo_evento, SUM(base_comissao) AS base, SUM(valor_comissao) AS comissao
        FROM {_FATO} WHERE {_WV} GROUP BY tipo_evento""", p)
    ev = {r["tipo_evento"]: r for r in eventos}
    so = {r["tipo_evento"]: r for r in somas}
    linhas = []
    # ORDEM_TIPOS primeiro; tipos DESCONHECIDOS (um futuro 8o tipo no dbt) entram
    # ao fim com rótulo fallback — nunca somem em silêncio (a linha de total vem
    # dos KPIs, que somam TUDO; omitir um tipo faria a tabela não fechar).
    extras = sorted((set(ev) | set(so)) - set(ORDEM_TIPOS))
    for t in ORDEM_TIPOS + extras:
        if t not in ev and t not in so:
            continue
        linhas.append({
            "tipo": t,
            "rotulo": ROTULOS_EVENTO.get(t, t),
            "rotulo_curto": ROTULOS_EVENTO_CURTO.get(t, t),
            "positivo": t in EVENTOS_POSITIVOS,
            "qtd_eventos": int(ev.get(t, {}).get("qtd_eventos") or 0),
            "valor_eventos": _f0(ev.get(t, {}).get("valor_eventos")),
            "base": _f0(so.get(t, {}).get("base")),
            "comissao": _f0(so.get(t, {}).get("comissao")),
        })
    return linhas


def _q_por_classe(p: tuple) -> List[Dict[str, Any]]:
    return _linhas(f"""
        SELECT codigo_classe, kit_carga, percentual_comissao,
               SUM(base_comissao) AS base, SUM(valor_comissao) AS comissao,
               COUNT(*) AS linhas,
               MAX(eh_sem_taxa) AS eh_sem_taxa,
               MAX(eh_canal_indefinido) AS eh_canal_indefinido
        FROM {_FATO} WHERE {_WV}
        GROUP BY codigo_classe, kit_carga, percentual_comissao
        ORDER BY SUM(valor_comissao) DESC""", p)


def _q_nf_attrs(p: tuple) -> List[Dict[str, Any]]:
    """Atributos por NF (constantes dentro da NF — MAX é só forma)."""
    return _linhas(f"""
        SELECT doc_entry, MAX(numero_documento) AS numero_documento,
               MAX(data_nf) AS data_nf, MAX(codigo_parceiro) AS codigo_parceiro,
               MAX(kit_carga) AS kit_carga, MAX(cancelado_nf) AS cancelado_nf,
               MAX(codigo_loja) AS codigo_loja
        FROM {_FATO} WHERE {_WV} GROUP BY doc_entry""", p)


def _q_eventos(p: tuple) -> List[Dict[str, Any]]:
    """Todos os eventos do vendedor na competência, no grão de EVENTO × NF."""
    return _linhas(f"""
        SELECT doc_entry, tipo_evento, origem_evento, doc_entry_origem,
               sequencia_origem,
               MAX(numero_origem) AS numero_origem,
               MAX(data_evento) AS data_evento,
               MAX(numero_parcela) AS numero_parcela,
               MAX(valor_evento) AS valor_evento,
               SUM(base_comissao) AS base, SUM(valor_comissao) AS comissao,
               COUNT(*) AS linhas,
               MAX(eh_data_futura) AS eh_data_futura
        FROM {_FATO} WHERE {_WV}
        GROUP BY doc_entry, tipo_evento, origem_evento, doc_entry_origem, sequencia_origem
        ORDER BY doc_entry, MAX(data_evento), tipo_evento""", p)


def _q_linhas_nf(p: tuple) -> List[Dict[str, Any]]:
    """Linha a linha da NF, agregando os eventos da competência (base/comissão Σ)."""
    return _linhas(f"""
        SELECT doc_entry, numero_linha,
               MAX(codigo_item) AS codigo_item, MAX(codigo_classe) AS codigo_classe,
               MAX(kit_carga) AS kit_carga,
               MAX(total_linha) AS total_linha, MAX(fracao_linha) AS fracao_linha,
               SUM(base_comissao) AS base, SUM(valor_comissao) AS comissao,
               COUNT(*) AS qtd_eventos,
               MIN(percentual_comissao) AS taxa_min, MAX(percentual_comissao) AS taxa_max,
               MAX(eh_sem_taxa) AS eh_sem_taxa,
               MAX(eh_canal_indefinido) AS eh_canal_indefinido
        FROM {_FATO} WHERE {_WV}
        GROUP BY doc_entry, numero_linha
        ORDER BY doc_entry, numero_linha""", p)


def _q_clawback_audit(p: tuple) -> List[Dict[str, Any]]:
    """Auditoria congelada do clawback (mart_vendas.wide_comissao_clawback), agregada por NC × NF."""
    return _linhas(f"""
        SELECT c.tipo_evento, c.doc_entry_nc, c.doc_entry_nf,
               MAX(c.numero_devolucao) AS numero_devolucao,
               SUM(c.valor_devolvido_linha) AS valor_devolvido,
               MAX(c.recebido_ate_data) AS recebido_ate_data,
               MAX(c.total_rateavel_nf) AS total_rateavel_nf,
               MAX(c.fracao_recebida) AS fracao_recebida,
               MAX(c.eh_baseline_ausente) AS eh_baseline_ausente
        FROM {_CLAW} c
        WHERE c.data_evento>=? AND c.data_evento<?
          AND c.doc_entry_nf IN (SELECT DISTINCT f.doc_entry FROM {_FATO} f WHERE {_WV_F})
        GROUP BY c.tipo_evento, c.doc_entry_nc, c.doc_entry_nf""",
        (p[1], p[2], *p))


def _q_nao_comissionaveis(p: tuple) -> List[Dict[str, Any]]:
    """Baixas das NFs do escopo que NÃO comissionam (NC aplicada/acerto — sem
    dinheiro). Contexto de conferência: sem recorte de competência de propósito
    (a história da NF explica por que o evento de comissão não existe).
    ORDER BY DESC de propósito: se o teto cortar, cai o ANTIGO, não a NC recente
    que explica a NF do mês (a exibição por NF reordena cronologicamente)."""
    return _linhas(f"""
        SELECT TOP {LIMITE_NAO_COMISSIONAVEIS}
               b.doc_entry_baixado AS doc_entry, b.data_baixa, b.numero_origem,
               b.contrapartida_encontro, b.valor_aplicado
        FROM {_BAIXAS} b
        WHERE b.tipo_documento_baixado='nf' AND b.atribuicao_meio='sem_dinheiro'
          AND b.doc_entry_baixado IN (SELECT DISTINCT f.doc_entry FROM {_FATO} f WHERE {_WV_F})
        ORDER BY b.data_baixa DESC""", p)


def _q_lojas_vendedor(p: tuple) -> List[Dict[str, Any]]:
    return _linhas(f"""
        SELECT f.codigo_loja, MAX(l.nome_loja) AS nome_loja,
               COUNT(DISTINCT f.doc_entry) AS qtd_nfs
        FROM {_FATO} f
        LEFT JOIN mart_comum.dim_loja l ON l.codigo_loja = f.codigo_loja
        WHERE {_WV_F}
        GROUP BY f.codigo_loja ORDER BY COUNT(DISTINCT f.doc_entry) DESC""", p)


def _q_nomes_clientes(p: tuple) -> Dict[str, str]:
    rows = _linhas(f"""
        SELECT DISTINCT f.codigo_parceiro, pa.nome_parceiro
        FROM {_FATO} f
        LEFT JOIN mart_comum.dim_parceiro pa ON pa.codigo_parceiro = f.codigo_parceiro
        WHERE {_WV_F}""", p)
    return {r["codigo_parceiro"]: (r["nome_parceiro"] or "—") for r in rows}


def _q_nomes_itens(p: tuple) -> Dict[str, str]:
    rows = _linhas(f"""
        SELECT DISTINCT f.codigo_item, i.nome_item
        FROM {_FATO} f
        LEFT JOIN mart_comum.dim_item i ON i.codigo_item = f.codigo_item
        WHERE {_WV_F}""", p)
    return {r["codigo_item"]: (r["nome_item"] or "—") for r in rows}


def _q_taxas_vigentes(ini: date) -> List[Dict[str, Any]]:
    """Taxas vigentes na competência (as-of; percentuais em PONTOS PERCENTUAIS)."""
    return _linhas(f"""
        SELECT codigo_classe, classe, descricao, comissao_varejo, comissao_atacado
        FROM {_TAXAS}
        WHERE vigencia_inicio <= ? AND vigencia_fim > ?
        ORDER BY codigo_classe""", (ini, ini))


def _q_resumo_escopo(codigos: List[int], ini: date, fim: date) -> List[Dict[str, Any]]:
    """Resumo do ESCOPO por hierarquia família → classe → subclasse × canal.
    Traz qtd de NFs distintas, base, comissão (net) e a TAXA (multiplicador)
    aplicada — por classe × canal. A hierarquia vem da dim_item (join 1:1 por
    codigo_item, sem fanout); a taxa, do próprio evento (percentual_comissao).
    Base do drill-down 'Resumo por canal e classe'. Agregado — sem truncagem.
    Independente de `_WV` (filtra por LISTA de vendedores), então leva o predicado
    de intercompany À MÃO: esquecê-lo faria o resumo divergir da capa e das seções
    no mesmo documento de pagamento."""
    if not codigos:
        return []
    ph = ",".join("?" for _ in codigos)
    return _linhas(f"""
        SELECT i.codigo_familia, i.nome_familia,
               i.codigo_classe, i.nome_classe,
               i.codigo_sub_classe, i.nome_sub_classe,
               f.kit_carga,
               MIN(f.percentual_comissao) AS taxa_min,
               MAX(f.percentual_comissao) AS taxa_max,
               COUNT(DISTINCT f.doc_entry) AS qtd_nfs,
               SUM(f.base_comissao) AS base,
               SUM(f.valor_comissao) AS comissao
        FROM {_FATO} f
        LEFT JOIN mart_comum.dim_item i ON i.codigo_item = f.codigo_item
        WHERE f.codigo_funcionario IN ({ph})
          AND f.data_evento >= ? AND f.data_evento < ?
          AND {_SEM_IC_F}
        GROUP BY i.codigo_familia, i.nome_familia, i.codigo_classe, i.nome_classe,
                 i.codigo_sub_classe, i.nome_sub_classe, f.kit_carga""",
        (*codigos, ini, fim))


def _montar_resumo(codigos: List[int], ini: date, fim: date) -> Dict[str, Any]:
    """Monta o drill-down do escopo: totais por CANAL (varejo/atacado — linha de
    resumo do topo) e a árvore FAMÍLIA → CLASSE → subclasse×canal (detalhe
    qtd/base/comissão + multiplicador da taxa). `total_comissao` fecha com a soma
    das comissões líquidas dos vendedores do escopo (invariante). Ordena por
    comissão desc em cada nível; leafs por canal (varejo, atacado, resto) e
    depois comissão desc."""
    rows = _q_resumo_escopo(codigos, ini, fim)
    ordem_canal = {"varejo": 0, "atacado": 1}
    canais_map: Dict[str, Dict[str, float]] = {}
    fam_map: Dict[str, Dict[str, Any]] = {}
    total_base = total_comissao = 0.0
    for r in rows:
        canal = r["kit_carga"] or "não classificado"
        base = _f0(r["base"])
        comissao = _f0(r["comissao"])
        t_min, t_max = _f0(r["taxa_min"]), _f0(r["taxa_max"])
        multiplicador = (_taxa_pct(t_max) if abs(t_max - t_min) < 1e-9
                         else f"{_taxa_pct(t_min)}–{_taxa_pct(t_max)}")
        # totais por canal + geral (invariante: Σ = comissão líquida do escopo)
        c = canais_map.setdefault(canal, {"base": 0.0, "comissao": 0.0})
        c["base"] += base
        c["comissao"] += comissao
        total_base += base
        total_comissao += comissao
        # árvore família → classe → leaf (subclasse × canal)
        fam = fam_map.setdefault(r["codigo_familia"] or "", {
            "nome": r["nome_familia"] or "(sem família)",
            "base": 0.0, "comissao": 0.0, "classes": {}})
        fam["base"] += base
        fam["comissao"] += comissao
        cls = fam["classes"].setdefault(r["codigo_classe"] or "", {
            "nome": r["nome_classe"] or "(sem classe)",
            "base": 0.0, "comissao": 0.0, "leafs": []})
        cls["base"] += base
        cls["comissao"] += comissao
        cls["leafs"].append({
            "subclasse": r["nome_sub_classe"] or "(sem subclasse)",
            "canal": canal,
            "cor_canal": CORES_CANAL.get(canal, "var(--crit)"),
            "multiplicador": multiplicador,
            "qtd_nfs": int(r["qtd_nfs"] or 0),
            "base": base,
            "comissao": comissao,
        })
    familias: List[Dict[str, Any]] = []
    for fam in sorted(fam_map.values(), key=lambda x: -x["comissao"]):
        classes = sorted(fam["classes"].values(), key=lambda x: -x["comissao"])
        for cls in classes:
            cls["leafs"].sort(key=lambda l: (ordem_canal.get(l["canal"], 9), -l["comissao"]))
        fam["classes"] = classes
        familias.append(fam)
    canais = [{"canal": k, "cor_canal": CORES_CANAL.get(k, "var(--crit)"),
               "base": v["base"], "comissao": v["comissao"]}
              for k, v in sorted(canais_map.items(),
                                 key=lambda kv: ordem_canal.get(kv[0], 9))]
    return {"tem_dados": bool(rows), "canais": canais, "familias": familias,
            "total_base": total_base, "total_comissao": total_comissao}


# ── Montagem por vendedor ────────────────────────────────────────────────────
def _rotulo_curto(texto: Optional[str], n: int = 36) -> str:
    """Trunca rótulo de gráfico (o tooltip carrega o texto completo) — rótulo
    comprido explode a zona de texto do barras_h e esmaga a área das barras."""
    t = texto or "—"
    return t if len(t) <= n else t[: n - 1] + "…"


def _rotulo_taxa_linha(r: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """(rotulo da taxa, alerta) de uma linha agregada — cobre taxa que mudou
    entre eventos da mesma linha (vigência nova no meio do caminho)."""
    if r.get("eh_canal_indefinido") == "sim":
        return "0% (canal indefinido)", "canal indefinido"
    if r.get("eh_sem_taxa") == "sim":
        return "0% (sem taxa)", "sem taxa vigente"
    t_min, t_max = _f0(r.get("taxa_min")), _f0(r.get("taxa_max"))
    if abs(t_max - t_min) < 1e-9:
        return _taxa_pct(t_max), None
    return f"{_taxa_pct(t_min)}–{_taxa_pct(t_max)}", None


def _contexto_vendedor(v: Dict[str, Any], ini: date, fim: date,
                       desc_classes: Dict[str, str]) -> Dict[str, Any]:
    """Contexto completo de UM vendedor (KPIs, composições, NFs com eventos,
    linhas e baixas não comissionáveis)."""
    cod = int(v["codigo_funcionario"])
    p = (cod, ini, fim)

    kpis = _q_kpis(p)
    por_tipo = _q_por_tipo(p)
    por_classe = _q_por_classe(p)
    nf_attrs = _q_nf_attrs(p)
    eventos = _q_eventos(p)
    linhas_nf = _q_linhas_nf(p)
    claw_audit = _q_clawback_audit(p)
    nao_comis = _q_nao_comissionaveis(p)
    lojas = _q_lojas_vendedor(p)
    nomes_clientes = _q_nomes_clientes(p)
    nomes_itens = _q_nomes_itens(p)

    base_liquida = _f0(kpis["base_liquida"])
    comissao_liquida = _f0(kpis["comissao_liquida"])
    kpis_ctx = {
        "comissao_liquida": comissao_liquida,
        "comissao_positiva": _f0(kpis["comissao_positiva"]),
        "abatimentos": -_f0(kpis["comissao_negativa"]),  # exibido como positivo
        "base_liquida": base_liquida,
        "qtd_nfs": int(kpis["qtd_nfs"] or 0),
        "qtd_eventos": int(kpis["qtd_eventos"] or 0),
        "qtd_clientes": int(kpis["qtd_clientes"] or 0),
        "base_taxa_zero": _f0(kpis["base_taxa_zero"]),
        "linhas_sem_taxa": int(kpis["linhas_sem_taxa"] or 0),
        "linhas_canal_indefinido": int(kpis["linhas_canal_indefinido"] or 0),
        "linhas_data_futura": int(kpis["linhas_data_futura"] or 0),
        "taxa_efetiva_pct": (comissao_liquida / base_liquida * 100
                             if base_liquida > 0.005 else None),
    }

    # composição por classe — rótulos, alerta e normalização (SUM de grupo 100%
    # NULL vem None do banco; o template compara `< 0` — None crasharia o render)
    for r in por_classe:
        r["base"] = _f0(r["base"])
        r["comissao"] = _f0(r["comissao"])
        r["descricao"] = desc_classes.get(r["codigo_classe"], "—")
        r["taxa_rotulo"], r["alerta"] = _rotulo_taxa_linha(
            {**r, "taxa_min": r["percentual_comissao"], "taxa_max": r["percentual_comissao"]})

    # auditoria de clawback por (tipo, NC, NF)
    audit_map = {(a["tipo_evento"], a["doc_entry_nc"], a["doc_entry_nf"]): a
                 for a in claw_audit}

    # NFs: attrs + eventos (rin1 agrupado por NC) + linhas + não comissionáveis
    nfs_map: Dict[int, Dict[str, Any]] = {}
    for a in nf_attrs:
        canal = a["kit_carga"] or "não classificado"
        nfs_map[a["doc_entry"]] = {
            "doc_entry": a["doc_entry"],
            "numero_documento": a["numero_documento"],
            "data_nf": a["data_nf"],
            "cliente_codigo": a["codigo_parceiro"],
            "cliente_nome": nomes_clientes.get(a["codigo_parceiro"], "—"),
            "canal": canal,
            "cor_canal": CORES_CANAL.get(canal, "var(--crit)"),
            "cancelado_nf": a["cancelado_nf"],
            "eventos": [], "linhas": [], "nao_comissionaveis": [],
        }

    # eventos rct2/itr1 entram direto; rin1 (clawback) agrupa por NC — o grão do
    # tijolo é por linha da NC e listar linha a linha da NC seria ruído.
    rin1_acc: Dict[Tuple[int, str, int], Dict[str, Any]] = {}
    for e in eventos:
        nf = nfs_map.get(e["doc_entry"])
        if nf is None:
            continue
        if e["origem_evento"] == "rin1":
            chave = (e["doc_entry"], e["tipo_evento"], e["doc_entry_origem"])
            acc = rin1_acc.get(chave)
            if acc is None:
                acc = {**e, "valor_evento": 0.0, "base": 0.0, "comissao": 0.0,
                       "linhas": 0, "linhas_nc": 0}
                rin1_acc[chave] = acc
                nf["eventos"].append(acc)
            # no rin1 o valor_evento é por LINHA da NC — aqui a soma é o total da NC
            acc["valor_evento"] += _f0(e["valor_evento"])
            acc["base"] += _f0(e["base"])
            acc["comissao"] += _f0(e["comissao"])
            acc["linhas"] += int(e["linhas"] or 0)
            acc["linhas_nc"] += 1
            if e["eh_data_futura"] == "sim":
                acc["eh_data_futura"] = "sim"
        else:
            # normaliza os somáveis (SUM pode vir None — NF de borda com
            # Σ total_linha = 0 gera base/comissão NULL na fato; o template
            # compara `< 0` e None derrubaria a chamada inteira)
            nf["eventos"].append({**e,
                                  "valor_evento": _f0(e["valor_evento"]),
                                  "base": _f0(e["base"]),
                                  "comissao": _f0(e["comissao"])})

    for nf in nfs_map.values():
        for e in nf["eventos"]:
            t = e["tipo_evento"]
            e["rotulo"] = ROTULOS_EVENTO.get(t, t)
            e["positivo"] = t in EVENTOS_POSITIVOS
            e["origem_rotulo"] = ROTULOS_ORIGEM.get(e["origem_evento"], e["origem_evento"])
            e["clawback"] = None
            if e["origem_evento"] == "rin1":
                a = audit_map.get((t, e["doc_entry_origem"], nf["doc_entry"]))
                if a:
                    e["clawback"] = {
                        "numero_devolucao": a["numero_devolucao"],
                        "valor_devolvido": _f0(a["valor_devolvido"]),
                        "recebido_ate_data": _f0(a["recebido_ate_data"]),
                        "total_rateavel_nf": _f0(a["total_rateavel_nf"]),
                        "fracao_recebida_pct": _f0(a["fracao_recebida"]) * 100,
                        "eh_baseline_ausente": a["eh_baseline_ausente"] == "sim",
                    }
        nf["eventos"].sort(key=lambda e: (e["data_evento"] or date.min,
                                          0 if e["positivo"] else 1))

    for r in linhas_nf:
        nf = nfs_map.get(r["doc_entry"])
        if nf is None:
            continue
        taxa_rotulo, alerta = _rotulo_taxa_linha(r)
        nf["linhas"].append({
            "numero_linha": r["numero_linha"],
            "codigo_item": r["codigo_item"],
            "nome_item": nomes_itens.get(r["codigo_item"], "—"),
            "codigo_classe": r["codigo_classe"],
            "descricao_classe": desc_classes.get(r["codigo_classe"], "—"),
            "total_linha": _f0(r["total_linha"]),
            "fracao_pct": _f0(r["fracao_linha"]) * 100,
            "taxa_rotulo": taxa_rotulo,
            "alerta": alerta,
            "base": _f0(r["base"]),
            "comissao": _f0(r["comissao"]),
            "qtd_eventos": int(r["qtd_eventos"] or 0),
        })

    for b in nao_comis:
        nf = nfs_map.get(b["doc_entry"])
        if nf is not None:
            nf["nao_comissionaveis"].append({
                "data": b["data_baixa"],
                "rotulo": b["contrapartida_encontro"] or "encontro sem dinheiro",
                "numero_origem": b["numero_origem"],
                "valor": _f0(b["valor_aplicado"]),
            })
    for nf in nfs_map.values():
        # a query vem DESC (proteção do teto); a exibição por NF é cronológica
        nf["nao_comissionaveis"].sort(key=lambda b: b["data"] or date.min)

    # totais e flags por NF; ordena por materialidade (|comissão|) e trunca
    nfs = list(nfs_map.values())
    for nf in nfs:
        nf["base_liquida"] = sum(l["base"] for l in nf["linhas"])
        nf["comissao_liquida"] = sum(l["comissao"] for l in nf["linhas"])
        # conta no MESMO grão do KPI (linha da NC = 1 evento) — o clawback é
        # agrupado por NC só visualmente; sem isto o Σ das NFs ≠ total do topo
        nf["qtd_eventos"] = sum(int(e.get("linhas_nc") or 1) for e in nf["eventos"])
        nf["tem_negativo"] = any(not e["positivo"] for e in nf["eventos"])
        nf["tem_clawback"] = any(e["tipo_evento"] == "clawback_devolucao"
                                 for e in nf["eventos"])
        nf["tem_taxa_zero"] = any(l["alerta"] for l in nf["linhas"])
        nf["tem_data_futura"] = any(e.get("eh_data_futura") == "sim"
                                    for e in nf["eventos"])
        # abatimento da NF (Σ das comissões negativas, em módulo) — alimenta o
        # chip "abatimento" do cabeçalho, para o estorno/cancelamento ficar
        # visível mesmo quando a NF fecha positiva (senão o desfazimento some na
        # varredura: fica só embutido no total, sem sinal no cabeçalho).
        nf["abatimentos"] = -sum(e["comissao"] for e in nf["eventos"]
                                 if not e["positivo"])
    nfs.sort(key=lambda n: (-abs(n["comissao_liquida"]), n["numero_documento"] or 0))
    truncado_nfs = len(nfs) > LIMITE_NFS_DETALHE
    qtd_nfs_total = len(nfs)
    nfs = nfs[:LIMITE_NFS_DETALHE]

    graf = {
        "classes": graficos.barras_h(
            [(_rotulo_curto(f"{r['codigo_classe']} · {r['descricao']}"), r["comissao"],
              f"{r['descricao']} ({r['kit_carga']}, {r['taxa_rotulo']}): "
              f"{moeda(r['comissao'])} sobre {moeda(r['base'])}")
             for r in por_classe[:10] if r["comissao"] > 0],
        ) if por_classe else None,
    }

    flags = {
        "tem_eventos": kpis_ctx["qtd_eventos"] > 0,
        "tem_negativos": kpis_ctx["abatimentos"] > 0.005,
        "tem_taxa_zero": kpis_ctx["base_taxa_zero"] > 0.005,
        "tem_data_futura": kpis_ctx["linhas_data_futura"] > 0,
        "truncado_nfs": truncado_nfs,
    }

    return {
        "vendedor": {
            "codigo": cod,
            "nome": v.get("nome_funcionario") or f"vendedor {cod}",
            "nome_completo_sap": v.get("nome_completo_sap"),
            "lojas": [{"codigo": r["codigo_loja"], "nome": r["nome_loja"] or "—",
                       "qtd_nfs": int(r["qtd_nfs"] or 0)} for r in lojas],
        },
        "kpis": kpis_ctx,
        "por_tipo": por_tipo,
        "por_classe": por_classe,
        "nfs": nfs,
        "qtd_nfs_total": qtd_nfs_total,
        "graficos": graf,
        "flags": flags,
    }


# ── Capa (2+ vendedores) ─────────────────────────────────────────────────────
def _capa(vendedores_ok: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Resumo do escopo + ranking — derivado dos contextos por vendedor (que
    por sua vez vêm de agregados SQL; nada aqui sai de lista truncada)."""
    ranking = sorted(vendedores_ok,
                     key=lambda v: -v["kpis"]["comissao_liquida"])
    linhas = [{
        "codigo": v["vendedor"]["codigo"],
        "nome": v["vendedor"]["nome"],
        # multi-loja fica VISÍVEL já na capa ("+N"): o escopo por loja seleciona
        # o time, mas os valores cobrem o mês inteiro do vendedor
        "loja": ((v["vendedor"]["lojas"][0]["nome"]
                  + (f" +{len(v['vendedor']['lojas']) - 1}"
                     if len(v["vendedor"]["lojas"]) > 1 else ""))
                 if v["vendedor"]["lojas"] else "—"),
        "qtd_nfs": v["kpis"]["qtd_nfs"],
        "qtd_eventos": v["kpis"]["qtd_eventos"],
        "base_liquida": v["kpis"]["base_liquida"],
        "abatimentos": v["kpis"]["abatimentos"],
        "comissao_liquida": v["kpis"]["comissao_liquida"],
        "taxa_efetiva_pct": v["kpis"]["taxa_efetiva_pct"],
        "base_taxa_zero": v["kpis"]["base_taxa_zero"],
    } for v in ranking]
    kpis = {
        "comissao_liquida": sum(l["comissao_liquida"] for l in linhas),
        "comissao_positiva": sum(v["kpis"]["comissao_positiva"] for v in vendedores_ok),
        "abatimentos": sum(l["abatimentos"] for l in linhas),
        "base_liquida": sum(l["base_liquida"] for l in linhas),
        "base_taxa_zero": sum(l["base_taxa_zero"] for l in linhas),
        "qtd_nfs": sum(l["qtd_nfs"] for l in linhas),
        "qtd_vendedores": len(linhas),
    }
    grafico = graficos.barras_h(
        [(_rotulo_curto(l["nome"], 28), l["comissao_liquida"],
          f"{l['nome']}: {moeda(l['comissao_liquida'])} em {l['qtd_nfs']} NF(s)")
         for l in linhas if l["comissao_liquida"] > 0][:20],
    )
    return {"kpis": kpis, "ranking": linhas, "grafico": grafico}


# ── Contexto completo ────────────────────────────────────────────────────────
def montar_contexto(
    resolvidos: List[Dict[str, Any]],
    loja_ctx: Optional[Dict[str, Any]],
    comp: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Executa todas as queries do escopo e devolve (contexto, falhas) prontos
    para `render.renderizar('comissoes.html.j2', contexto)`.

    Falha de UM vendedor não derruba o lote: a seção dele vira um card de falha
    no HTML e um item em `falhas` no retorno da tool.
    """
    ini, fim = comp["ini"], comp["fim"]
    taxas_rows = _q_taxas_vigentes(ini)
    desc_classes = {r["codigo_classe"]: (r["descricao"] or "").lower()
                    for r in taxas_rows}

    secoes: List[Dict[str, Any]] = []
    falhas: List[Dict[str, Any]] = []
    for v in resolvidos:
        try:
            secoes.append(_contexto_vendedor(v, ini, fim, desc_classes))
        except Exception as e:  # noqa: BLE001 — isola a falha do vendedor
            falha = {"codigo": v.get("codigo_funcionario"),
                     "nome": v.get("nome_funcionario"), "erro": str(e)}
            falhas.append(falha)
            secoes.append({"falha": falha})

    ok = [s for s in secoes if "falha" not in s]
    classes_usadas = sorted({r["codigo_classe"] for s in ok
                             for r in s["por_classe"] if r["codigo_classe"]})

    if loja_ctx and len(resolvidos) != 1:
        descricao = f"loja {loja_ctx['nome_loja']}"
    elif len(resolvidos) == 1 and ok:
        descricao = ok[0]["vendedor"]["nome"]
    elif len(resolvidos) == 1:
        descricao = str(resolvidos[0].get("nome_funcionario") or "1 vendedor")
    else:
        descricao = f"{len(resolvidos)} vendedores"

    # códigos das seções OK (não de `resolvidos`): o resumo do escopo cobre o
    # MESMO conjunto que a capa (_capa(ok)). Se a seção de um vendedor falha
    # (card de falha isolado), somar esse vendedor só no resumo exibiria dois
    # "totais do escopo" divergentes no mesmo documento de pagamento.
    codigos_escopo = [s["vendedor"]["codigo"] for s in ok]
    resumo = _montar_resumo(codigos_escopo, ini, fim)

    contexto = {
        "escopo": {
            "multi": len(resolvidos) > 1,
            "descricao": descricao,
            "loja": loja_ctx,
            "qtd_vendedores": len(resolvidos),
        },
        "competencia": comp,
        "capa": _capa(ok) if len(resolvidos) > 1 and ok else None,
        "vendedores": secoes,
        "taxas": {"linhas": taxas_rows, "vigencia": ini,
                  "classes_usadas": classes_usadas},
        "resumo": resumo,
        # limites exibidos na metodologia — fonte única aqui, nunca hardcoded no template
        "limites": {"nfs_detalhe": LIMITE_NFS_DETALHE},
        "posicao_de": date.today(),
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }
    return contexto, falhas
