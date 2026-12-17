#!/usr/bin/env python3
"""Tool relatorio_comissoes — dossiê HTML de comissão de vendedores.

Camada FINA: resolve vendedores/loja e a competência, monta o contexto
(relatorios/comissoes/dados.py), renderiza o template (relatorios/templates/
comissoes.html.j2) e salva localmente (export.core). Editar o
conteúdo/visual do relatório = editar o template/CSS ou a camada de dados —
esta tool não muda.

Diferente do receber/pagar (1 arquivo por parceiro): aqui é 1 ARQUIVO POR
CHAMADA — capa com ranking + seção colapsável por vendedor + NFs colapsáveis
(decisão de 29/07/2026, para loja inteira caber em 1 link).

Substitui a antiga `comissoes_loja` (removida em 29/07/2026 — a fonte legada
vw_comissoes_hana foi dropada; a fonte agora é a mart_vendas.fato_comissoes v2).
"""
import os
import tempfile
from typing import Any, Dict, List

from app import mcp
from export.core import nome_arquivo_seguro, publicar
from relatorios.render import renderizar
from relatorios.comissoes import dados

LIMITE_VENDEDORES_POR_CHAMADA = 20


@mcp.tool()
def relatorio_comissoes(
    vendedores: str = "",
    loja: str = "",
    competencia: str = "",
    entrega: str = "link",
) -> Dict[str, Any]:
    """Gera o relatório HTML de COMISSÃO dos vendedores em uma competência.

    Use quando o usuário pedir "relatório de comissão do vendedor X / da loja
    Y", a conferência da comissão do mês, ou o detalhamento nota a nota do que
    entrou (recebimentos, aplicações) e do que abateu (cancelamentos, estornos,
    clawback de devolução). Regime de CAIXA por eventos datados: a competência
    corta pela data do recebimento/encontro/NC, nunca pela data da NF.

    O relatório é UM arquivo por chamada: capa com ranking (quando 2+
    vendedores), uma seção colapsável por vendedor (KPIs, composição por tipo
    de evento e por classe × taxa) e, dentro dela, cada NF colapsável com a
    linha do tempo dos eventos (incl. a conta congelada do clawback e as baixas
    que NÃO comissionam, como NC aplicada) e o detalhe linha a linha (fração de
    rateio, taxa aplicada e comissão). Anexo com as taxas vigentes.

    Venda INTERCOMPANY — NF para cliente do grupo 111 (empresas do próprio grupo),
    exceto a emitida pela filial 9 — NÃO comissiona e fica FORA do relatório: é a
    mesma regra do faturamento. O relatório não mostra nem soma o que foi excluído e
    não há parâmetro para incluí-la. Se o usuário estranhar a falta de uma NF para
    empresa do grupo, é essa a razão (a marca usa o grupo ATUAL do cadastro do
    parceiro).

    Args:
        vendedores: um ou mais vendedores separados por vírgula — aceita código
            exato ('156') e/ou parte do nome ('jucier'). Nome com 2+ candidatos
            (há homônimos) vira pendência no retorno com o nome completo de
            cada um (mostre a lista e peça para escolher; nunca adivinhe).
        loja: código ('07') ou nome ('alcantara') da loja — seleciona o TIME:
            todos os vendedores com evento de comissão na loja na competência
            (intercompany não conta: quem só vendeu a empresa do grupo não entra no
            time). A seção de cada vendedor cobre o mês INTEIRO dele, incluindo NFs de
            outras lojas (comissão é do vendedor, não da loja — o cabeçalho da
            seção lista as lojas dele). Combinável com `vendedores`; pelo menos
            um dos dois é obrigatório.
        competencia: mês de apuração 'MM/AAAA' (ex.: '07/2026'). Vazio = mês
            corrente. O regime começa em 06/2026 — não há comissão anterior.
        entrega: 'link' (padrão) salva o HTML e devolve o caminho local.
            'html' devolve o HTML inteiro na
            resposta (só quando resolver exatamente 1 vendedor — uso local/dev).

    Retorna: {relatorio: {url|html, nome_arquivo, competencia, resumo:
    [{codigo, nome, loja, qtd_nfs, comissao_liquida, abatimentos,
    base_taxa_zero}]}, pendencias: [{termo, motivo, candidatos}], falhas?,
    aviso?}. Cite a comissão líquida por vendedor na resposta junto do caminho do arquivo.

    Notas: máximo de 20 vendedores por chamada (uma loja inteira cabe); o
    arquivo contém dados pessoais de vendedores e clientes (LGPD). Guarde o arquivo em local seguro.
    """
    if (not vendedores or not vendedores.strip()) and (not loja or not loja.strip()):
        raise ValueError(
            "Informe `vendedores` (código exato e/ou parte do nome, separados por "
            "vírgula) e/ou `loja` (código ou nome) — ex.: vendedores='156' ou "
            "loja='alcantara'."
        )
    if entrega not in ("link", "html"):
        raise ValueError("`entrega` deve ser 'link' (arquivo local) ou 'html' (inline).")

    comp = dados.parse_competencia(competencia)
    resolvidos, pendencias, loja_ctx = dados.resolver_vendedores(
        vendedores, loja, comp["ini"], comp["fim"])

    aviso = None
    if len(resolvidos) > LIMITE_VENDEDORES_POR_CHAMADA:
        # os pedidos NOMINALMENTE vêm primeiro na lista (resolver_vendedores) —
        # o corte só derruba a cauda da expansão da loja, e diz QUEM ficou fora.
        fora = resolvidos[LIMITE_VENDEDORES_POR_CHAMADA:]
        nomes_fora = ", ".join(
            f"{v.get('nome_funcionario') or '?'} ({v['codigo_funcionario']})"
            for v in fora[:10])
        aviso = (
            f"Escopo tinha {len(resolvidos)} vendedores; gerados os "
            f"{LIMITE_VENDEDORES_POR_CHAMADA} primeiros. Ficaram de fora: "
            f"{nomes_fora}{' e outros' if len(fora) > 10 else ''} — "
            f"chame de novo com eles se precisar."
        )
        resolvidos = resolvidos[:LIMITE_VENDEDORES_POR_CHAMADA]
    if entrega == "html" and len(resolvidos) > 1:
        raise ValueError("entrega='html' aceita apenas 1 vendedor por chamada.")

    resultado: Dict[str, Any] = {"pendencias": pendencias, "total_gerados": 0}
    if aviso:
        resultado["aviso"] = aviso
    if not resolvidos:
        if loja_ctx and not pendencias:
            # loja VÁLIDA, só que sem evento de comissão no mês (inclui a loja que só
            # vendeu a empresa do grupo: o roster não conta intercompany) — não há
            # pendência nenhuma a resolver; dizer isso com todas as letras.
            resultado["acao_sugerida"] = (
                f"a loja {loja_ctx['nome_loja']} ({loja_ctx['codigo_loja']}) não tem "
                f"eventos de comissão na competência {comp['mes']} — nada a relatar "
                f"(venda intercompany não comissiona e fica fora do relatório)."
            )
        elif pendencias:
            resultado["acao_sugerida"] = (
                "nenhum relatório gerado — resolva as pendências (mostre os candidatos "
                "ao usuário e chame de novo com o código exato)"
            )
        else:
            resultado["acao_sugerida"] = (
                "nenhum vendedor resolvido — verifique os termos informados."
            )
        return resultado

    contexto, falhas = dados.montar_contexto(resolvidos, loja_ctx, comp)
    if falhas:
        resultado["falhas"] = falhas
    ok = [s for s in contexto["vendedores"] if "falha" not in s]
    if not ok:
        resultado["acao_sugerida"] = (
            "nenhum relatório gerado — todas as seções de vendedor falharam "
            "(ver `falhas`)"
        )
        return resultado

    html = renderizar("comissoes.html.j2", contexto)
    resumo: List[Dict[str, Any]] = [{
        "codigo": s["vendedor"]["codigo"],
        "nome": s["vendedor"]["nome"],
        "loja": (s["vendedor"]["lojas"][0]["nome"] if s["vendedor"]["lojas"] else None),
        "qtd_nfs": s["kpis"]["qtd_nfs"],
        "comissao_liquida": round(s["kpis"]["comissao_liquida"], 2),
        "abatimentos": round(s["kpis"]["abatimentos"], 2),
        "base_taxa_zero": round(s["kpis"]["base_taxa_zero"], 2),
    } for s in ok]

    relatorio: Dict[str, Any] = {
        "competencia": comp["mes"],
        "escopo": contexto["escopo"]["descricao"],
        "resumo": resumo,
    }
    if entrega == "html":
        relatorio["html"] = html
    else:
        if loja_ctx and len(resolvidos) != 1:
            slug = f"loja_{loja_ctx['codigo_loja']}"
        elif len(resolvidos) == 1:
            slug = str(resolvidos[0]["codigo_funcionario"])
        else:
            slug = f"{len(resolvidos)}_vendedores"
        nome_final = nome_arquivo_seguro(
            f"comissoes_{comp['ini']:%Y_%m}_{slug}",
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
