#!/usr/bin/env python3
"""Tool relatorio_despesas — dossiê HTML de despesas por loja.

Camada FINA: resolve lojas e o período, monta o contexto
(relatorios/despesas/dados.py), renderiza o template (relatorios/templates/
despesas.html.j2) e salva localmente (export.core). Editar o
conteúdo/visual do relatório = editar o template/CSS ou a camada de dados —
esta tool não muda.

Como o relatorio_comissoes: 1 ARQUIVO POR CHAMADA — capa com ranking (2+
lojas) + seção colapsável por loja + documentos colapsáveis.

Escopo deliberado: SÓ o braço 'nota' da wide_despesas (despesa com documento
fiscal — é onde existe loja). O braço 'sem_nota' (juros/tarifas/razão) não tem
loja por natureza e fica fora — o relatório declara isso na capa e na
metodologia (decisão do usuário, 17/08/2026).
"""
import os
import tempfile
from typing import Any, Dict, List

from app import mcp
from export.core import nome_arquivo_seguro, publicar
from relatorios.render import renderizar
from relatorios.despesas import dados

LIMITE_LOJAS_POR_CHAMADA = 10


@mcp.tool()
def relatorio_despesas(
    lojas: str = "",
    competencia: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    entrega: str = "link",
) -> Dict[str, Any]:
    """Gera o relatório HTML de DESPESAS de uma ou mais lojas em um período.

    Use quando o usuário pedir "relatório de despesas da loja X", "quanto a
    loja X gastou", a conferência do gasto do mês ou o detalhamento nota a
    nota da despesa. Cobre APENAS despesa com documento fiscal (NF de compra/
    serviço — o valor da devolução abate): juros, tarifas e lançamentos
    manuais do razão não têm loja e ficam fora (o relatório declara quanto
    ficou fora no período).

    O relatório é UM arquivo por chamada: capa com ranking (quando 2+ lojas)
    e uma seção colapsável por loja com KPIs contra a média móvel dos 3 meses
    fechados anteriores (no mês em andamento, projeção de fechamento), evolução
    mensal, composição por categoria/conta/fornecedor, **PREVISTO × REALIZADO
    do mês pedido** (previsto = média dos 3 meses anteriores, aberta despesa a
    despesa em recorrente + variável; realizado = o que veio no mesmo
    fornecedor × conta) e o detalhe nota a nota, linha a linha.

    O previsto é sempre do PRÓPRIO mês pedido, nunca do seguinte — só a base de
    3 meses fechados que o antecede o prevê. Em mês fechado a seção é o backtest
    do método; em mês corrente, o checklist do que falta lançar (o realizado é
    parcial e as recorrentes que ainda não vieram ficam marcadas). Em relatório
    por INTERVALO de datas a seção não aparece.

    Com o mês ainda em andamento entra também **"o mês seguinte — o que já
    está comprometido"**: a lista das despesas contratadas (as recorrentes,
    pelo valor típico) e a faixa do que costuma vir de variável. Não é uma
    segunda previsão — a previsão fechada do mês seguinte só existe quando o
    mês corrente fechar; é a separação entre o que chega de qualquer jeito e o
    que é aposta.

    Args:
        lojas: uma ou mais lojas separadas por vírgula — aceita código exato
            ('02', '13') e/ou parte do nome ('bonsucesso'). Nome com 0 ou 2+
            candidatos vira pendência no retorno (mostre a lista e peça para
            escolher; nunca adivinhe). Obrigatório.
        competencia: mês 'MM/AAAA' (ex.: '05/2026'). Vazio = mês corrente até
            hoje. Dados de loja existem de 01/2024 em diante.
        data_inicio: começo de um intervalo customizado 'AAAA-MM-DD'
            (alternativa à competencia — não combine os dois).
        data_fim: fim do intervalo 'AAAA-MM-DD'; vazio = hoje.
        entrega: 'link' (padrão) salva o HTML e devolve o caminho local.
            'html' devolve o HTML inteiro na
            resposta (só quando resolver exatamente 1 loja — uso local/dev).

    Retorna: {relatorio: {url|html, nome_arquivo, periodo, resumo: [{codigo,
    nome, realizado, qtd_documentos, previsto, delta_pct, recorrentes_faltando,
    valor_faltando}]}, pendencias: [{termo, motivo, candidatos}], falhas?,
    aviso?}. `previsto` é a média dos 3 meses fechados anteriores (no modo
    intervalo, só a régua de comparação). Cite o realizado e o delta contra o
    previsto por loja na resposta, junto do caminho do arquivo — e, no mês corrente, que o
    realizado é parcial.

    Notas: máximo de 10 lojas por chamada; o arquivo contém fornecedores e
    valores de compra (confidencial). Guarde o arquivo em local seguro.
    """
    if not lojas or not lojas.strip():
        raise ValueError(
            "Informe `lojas` (código exato e/ou parte do nome, separados por "
            "vírgula) — ex.: lojas='02' ou lojas='bonsucesso, japeri'."
        )
    if entrega not in ("link", "html"):
        raise ValueError("`entrega` deve ser 'link' (arquivo local) ou 'html' (inline).")

    per = dados.parse_periodo(competencia, data_inicio, data_fim)
    resolvidas, pendencias = dados.resolver_lojas(lojas)

    aviso = None
    if len(resolvidas) > LIMITE_LOJAS_POR_CHAMADA:
        fora = resolvidas[LIMITE_LOJAS_POR_CHAMADA:]
        nomes_fora = ", ".join(
            f"{l.get('nome_loja') or '?'} ({l['codigo_loja']})" for l in fora)
        aviso = (
            f"Escopo tinha {len(resolvidas)} lojas; geradas as "
            f"{LIMITE_LOJAS_POR_CHAMADA} primeiras. Ficaram de fora: "
            f"{nomes_fora} — chame de novo com elas se precisar."
        )
        resolvidas = resolvidas[:LIMITE_LOJAS_POR_CHAMADA]
    if entrega == "html" and len(resolvidas) > 1:
        raise ValueError("entrega='html' aceita apenas 1 loja por chamada.")

    resultado: Dict[str, Any] = {"pendencias": pendencias, "total_gerados": 0}
    if aviso:
        resultado["aviso"] = aviso
    if not resolvidas:
        resultado["acao_sugerida"] = (
            "nenhum relatório gerado — resolva as pendências (mostre os candidatos "
            "ao usuário e chame de novo com o código exato)"
            if pendencias else
            "nenhuma loja resolvida — verifique os termos informados."
        )
        return resultado

    contexto, falhas = dados.montar_contexto(resolvidas, per)
    if falhas:
        resultado["falhas"] = falhas
    ok = [s for s in contexto["lojas"] if "falha" not in s]
    if not ok:
        resultado["acao_sugerida"] = (
            "nenhum relatório gerado — todas as seções de loja falharam (ver `falhas`)"
        )
        return resultado

    html = renderizar("despesas.html.j2", contexto)
    resumo: List[Dict[str, Any]] = [{
        "codigo": s["loja"]["codigo"],
        "nome": s["loja"]["nome"],
        "realizado": round(s["kpis"]["total"], 2),
        "qtd_documentos": s["kpis"]["qtd_documentos"],
        # no modo mês a média dos 3 fechados É o previsto do mês (mesma régua)
        "previsto": round(s["kpis"]["media_3m"], 2),
        "delta_pct": (round(s["kpis"]["delta_pct"], 1)
                      if s["kpis"]["delta_pct"] is not None else None),
        "recorrentes_faltando": (s["previsto_realizado"]["qtd_faltando"]
                                 if s["previsto_realizado"] else None),
        "valor_faltando": (round(s["previsto_realizado"]["valor_faltando"], 2)
                           if s["previsto_realizado"] else None),
    } for s in ok]

    relatorio: Dict[str, Any] = {
        "periodo": per["rotulo"],
        "escopo": contexto["escopo"]["descricao"],
        "resumo": resumo,
    }
    if entrega == "html":
        relatorio["html"] = html
    else:
        if len(resolvidas) == 1:
            slug = f"loja_{resolvidas[0]['codigo_loja']}"
        else:
            slug = f"{len(resolvidas)}_lojas"
        nome_final = nome_arquivo_seguro(
            f"despesas_{per['ini']:%Y_%m}_{slug}",
            contexto["escopo"]["descricao"], "html")
        fd, caminho = tempfile.mkstemp(suffix=".html", prefix="relatorio_")
        os.close(fd)
        try:
            with open(caminho, "w", encoding="utf-8") as f:
                f.write(html)
            relatorio.update(publicar(caminho, nome_final))
        finally:
            try:
                os.remove(caminho)
            except OSError:
                pass

    resultado["relatorio"] = relatorio
    resultado["total_gerados"] = len(resumo)
    return resultado
