#!/usr/bin/env python3
"""Tool relatorio_contas_a_pagar — dossiê HTML de contas a pagar por fornecedor.

Camada FINA: resolve os fornecedores pedidos, monta o contexto (relatorios/
contas_a_pagar/dados.py), renderiza o template (relatorios/templates/
contas_a_pagar.html.j2) e salva localmente (export.core).
Editar o conteúdo/visual do relatório = editar o template/CSS ou a camada de
dados — esta tool não muda. É o espelho da relatorio_contas_a_receber, do
lado PASSIVO (fornecedores).
"""
import os
import tempfile
from typing import Any, Dict, List

from app import mcp
from export.core import nome_arquivo_seguro, publicar
from relatorios.render import renderizar
from relatorios.contas_a_pagar import dados

LIMITE_FORNECEDORES_POR_CHAMADA = 5


@mcp.tool()
def relatorio_contas_a_pagar(fornecedores: str, entrega: str = "link") -> Dict[str, Any]:
    """Gera o relatório HTML completo de CONTAS A PAGAR de um ou mais fornecedores.

    Use quando o usuário pedir "o relatório de contas a pagar do fornecedor X",
    o dossiê de um fornecedor, ou a posição detalhada do que devemos (vencido +
    a vencer + histórico de pagas) a fornecedores específicos. O relatório tem
    4 seções: resumo da posição (aging da NOSSA dívida, análise), vencidos nota
    a nota (dossiê por NF de entrada: parcelas pagas/vencidas/a vencer, rastro
    de pagamentos/encontros e bloqueio de pagamento), análises e KPIs do nosso
    comportamento de pagamento (inclui contas pagas), e contas a vencer
    (cronograma de desembolso + leitura de compromissos). Um arquivo HTML por
    fornecedor.

    Args:
        fornecedores: um ou mais fornecedores separados por vírgula — aceita
            código exato ('MR00019') e/ou parte do nome ('placo, knauf').
            Nome com 2+ candidatos vira pendência no retorno (mostre a lista
            e peça para escolher; nunca adivinhe). Máximo de
            5 relatórios por chamada.
        entrega: 'link' (padrão) salva cada HTML e devolve o caminho local
            por arquivo. 'html' devolve o HTML
            inteiro na resposta (só 1 fornecedor por chamada — uso local/dev).

    Retorna: {relatorios: [{codigo, nome, url|html, nome_arquivo, posicao:
    {total_devido, total_vencido, total_a_vencer, total_creditos}}],
    pendencias: [{termo, motivo, candidatos}], aviso?}. Cite os números de
    `posicao` na resposta junto do caminho do arquivo (total_devido = o que NÓS devemos).

    Notas: análises de carteira agregada dentro do relatório excluem
    intercompany (grupos 111/119). O arquivo pode conter dados pessoais (LGPD).
    Guarde o arquivo em local seguro.
    """
    if not fornecedores or not fornecedores.strip():
        raise ValueError(
            "Informe `fornecedores`: código exato (ex.: 'MR00019') e/ou parte do nome "
            "(ex.: 'placo'), separados por vírgula."
        )
    if entrega not in ("link", "html"):
        raise ValueError("`entrega` deve ser 'link' (arquivo local) ou 'html' (inline).")

    resolvidos, pendencias = dados.resolver_fornecedores(fornecedores)

    aviso = None
    if len(resolvidos) > LIMITE_FORNECEDORES_POR_CHAMADA:
        aviso = (
            f"Pedido tinha {len(resolvidos)} fornecedores; gerados os "
            f"{LIMITE_FORNECEDORES_POR_CHAMADA} primeiros. Chame de novo com o restante."
        )
        resolvidos = resolvidos[:LIMITE_FORNECEDORES_POR_CHAMADA]
    if entrega == "html" and len(resolvidos) > 1:
        raise ValueError("entrega='html' aceita apenas 1 fornecedor por chamada.")

    relatorios: List[Dict[str, Any]] = []
    falhas: List[Dict[str, Any]] = []
    for c in resolvidos:
        codigo = c["codigo_parceiro"]
        # Degradação parcial: um fornecedor que falha (query/borda de dado/upload)
        # NÃO descarta os relatórios já gerados dos outros — vira item em `falhas`.
        try:
            contexto = dados.montar_contexto(codigo)
            html = renderizar("contas_a_pagar.html.j2", contexto)
            posicao = contexto["posicao"]
            item: Dict[str, Any] = {
                "codigo": codigo,
                "nome": c["nome_parceiro"],
                "posicao": {
                    "total_devido": round(posicao["total_devido"], 2),
                    "total_vencido": round(posicao["total_vencido"], 2),
                    "total_a_vencer": round(posicao["total_a_vencer"], 2),
                    "total_creditos": round(posicao["total_creditos"], 2),
                    "dias_atraso_max": posicao["dias_atraso_max"],
                },
            }
            if entrega == "html":
                item["html"] = html
            else:
                nome_final = nome_arquivo_seguro(
                    f"contas_a_pagar_{codigo}", c["nome_parceiro"], "html")
                fd, caminho = tempfile.mkstemp(suffix=".html", prefix="relatorio_")
                os.close(fd)
                try:
                    with open(caminho, "w", encoding="utf-8") as f:
                        f.write(html)
                    item.update(publicar(caminho, nome_final))
                finally:
                    try:
                        os.remove(caminho)
                    except OSError:
                        pass
            relatorios.append(item)
        except Exception as e:  # noqa: BLE001 — isola a falha do fornecedor, não da chamada
            falhas.append({"codigo": codigo, "nome": c["nome_parceiro"], "erro": str(e)})

    resultado: Dict[str, Any] = {
        "relatorios": relatorios,
        "pendencias": pendencias,
        "total_gerados": len(relatorios),
    }
    if falhas:
        resultado["falhas"] = falhas
    if aviso:
        resultado["aviso"] = aviso
    if not relatorios and (pendencias or falhas):
        resultado["acao_sugerida"] = (
            "nenhum relatório gerado — resolva as pendências (mostre os candidatos "
            "ao usuário e chame de novo com o código exato)"
        )
    return resultado
