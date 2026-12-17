#!/usr/bin/env python3
"""Tool relatorio_dre_loja — a DRE gerencial completa da Fast de uma competência,
em HTML com filtros de compra ordem e centro de custo na própria página (V6,
19/11/2026, PLANO_relatorio_dre_co_cc.md).

Camada FINA: resolve a competência, monta o contexto (relatorios/dre_loja/
dados.py), renderiza o template (relatorios/templates/dre_loja.html.j2) e entrega
por link (export.core). A classificação (a CO e o CC de cada linha) é do dbt;
nem a tool nem a página decidem regra.
"""
import os
import tempfile
from typing import Any, Dict

from app import mcp
from export.core import nome_arquivo_seguro, publicar
from relatorios.render import renderizar
from relatorios.dre_loja import dados


def _r(v: Any) -> Any:
    return round(v, 2) if isinstance(v, float) else v


@mcp.tool()
def relatorio_dre_loja(competencia: str = "", entrega: str = "link") -> Dict[str, Any]:
    """Gera a DRE gerencial COMPLETA da Fast de uma competência — página HTML com filtros de compra ordem (CO) e centro de custo (CC).

    Use quando pedirem a DRE, o resultado do mês, o resultado de uma loja, de
    uma compra ordem ou de um centro de custo. A página traz SEMPRE a DRE
    inteira do mês (receita e deduções, CMV calculado, outras receitas
    operacionais, custos diretos, despesas operacionais, outras despesas e
    rateios), com drill até o documento, e dois
    filtros na própria página: compra ordem e centro de custo (a linha entra se
    a CO e o CC dela estiverem marcados; SEM_CO e SEM_CC = sem preenchimento).
    Cada lista mostra só as opções com valor no que está marcado na outra, e a
    caixa "Mostrar rateios", desmarcada, tira os rateios da página e das somas.
    Não há filtro de loja: a loja é a compra ordem dela (CO_BON = Bonsucesso).
    Para responder sobre uma CO ou um CC, use `por_compra_ordem` ou
    `por_centro_custo` do retorno e mande o caminho do arquivo, avisando que dá para filtrar
    na página.

    Deduções da receita: cancelamento, devolução e, lançados pelo financeiro,
    o estorno de receita (só lançamento manual) e ICMS, COFINS e PIS (só a nota
    de entrada da guia de recolhimento e o lançamento manual, com a CO e o CC
    da linha). O imposto destacado em cada nota de venda NÃO entra na DRE.
    O frete e a bonificação (item 3.1.4) ficam no bloco "Outras receitas
    operacionais", entre o CMV e o lucro bruto: somam no lucro bruto, não na
    receita líquida.

    Rateios: o custo de gerência (CSC, Japeri e gerência comercial) que o
    financeiro divide pelas unidades e digita no SAP tem bloco próprio,
    "Rateios", depois de "Outras despesas", e entra como despesa, com a CO e
    o CC digitados. Vem de uma tabela à parte
    (mart_financeiro.fato_dre_rateios), que só tem o mês, sem ano.
    `despesa_total` e `resultado` já incluem o rateio; `totais.rateios` é só
    ele (negativo), e `outras_despesas` não o inclui. O retorno não muda com a
    caixa "Mostrar rateios" da página: resultado sem rateio = `resultado` menos
    `totais.rateios`.

    Classificação (do DW, não da tool): na receita, a CO e o CC da nota pelo
    canal — varejo e obras, a CO da loja que faturou com CC_DLJ ou CC_OBR;
    atacado, CO_ATA (CO_TEL na televendas) com CC_ATA; franquias, CO_FRANQ com
    CC_FRQ; Paraguai, CO_PRG com CC_PRG; o CMV segue a nota. Na despesa (a cópia
    do relatório "DRE por linha" do SAP: NF de entrada, esboço e lançamento
    manual) e na bonificação (o lançamento manual na conta do razão, de 10/2026
    em diante; estimada antes, seguindo a nota), a CO e o CC da linha. Fora da DRE: a fábrica (CC_FAB,
    CO_FAB, CO_MAX, CO_CCN e a loja 49 de 11/2026 em diante), nota sem kit,
    conta de compensação, esboço recusado, nota de compra cancelada, o
    lançamento manual que foi estornado e o estorno dele (em qualquer mês) e as
    contas fora da DRE.

    Args:
        competencia: mês 'MM/AAAA' (ex.: '10/2026'). Vazio = mês corrente
            (parcial, dados da reconstrução das 06:00). Piso 01/2026; a despesa
            começa em 08/2026. Mês futuro é aceito (só parcelas a vencer de NF
            de entrada parcelada; mes_futuro=true: diga que não é previsão).
        entrega: 'link' (padrão) salva o HTML e devolve o caminho local.
            'html' devolve o HTML inteiro.

    Retorna: {relatorio: {url|html, nome_arquivo, periodo, competencia,
    mes_futuro, corrente, totais: {receita_bruta, cancelamento, devolucao,
    estorno_receita, imposto_sobre_venda, receita_frete, receita_bonificacao,
    receita_liquida, cmv, outras_receitas_operacionais, lucro_bruto, custos_diretos,
    despesas_operacionais, outras_despesas, rateios, despesa_total, resultado},
    margem_bruta_pct, cobertura_cmv_pct, por_compra_ordem: [{codigo, nome,
    receita_liquida, lucro_bruto, despesa, resultado}], por_centro_custo: [...]},
    avisos}. Valores em crédito − débito (receita positiva; CMV e despesa
    negativos). Arquivo local confidencial.
    """
    if entrega not in ("link", "html"):
        raise ValueError("`entrega` deve ser 'link' (arquivo local) ou 'html' (inline).")

    per = dados.parse_periodo(competencia)
    contexto = dados.montar_contexto(per)
    html = renderizar("dre_loja.html.j2", contexto)

    def _resumo(linhas):
        return [{k: _r(v) for k, v in r.items()} for r in linhas]

    cob = contexto["cobertura_cmv"]["pct"]
    relatorio: Dict[str, Any] = {
        "periodo": per["rotulo"],
        "competencia": per["mes"],
        "mes_futuro": per["futuro"],
        "corrente": per["corrente"],
        "totais": {k: _r(v) for k, v in contexto["totais"].items()},
        "margem_bruta_pct": _r(contexto["margem_bruta"]),
        "cobertura_cmv_pct": _r(cob),
        "por_compra_ordem": _resumo(contexto["resumo_co"]),
        "por_centro_custo": _resumo(contexto["resumo_cc"]),
    }
    nome_final = nome_arquivo_seguro(f"dre_{per['ini']:%Y_%m}", "DRE completa", "html")
    relatorio["nome_arquivo"] = nome_final

    if entrega == "html":
        relatorio["html"] = html
    else:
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
    return {"relatorio": relatorio, "avisos": contexto["avisos"]}
