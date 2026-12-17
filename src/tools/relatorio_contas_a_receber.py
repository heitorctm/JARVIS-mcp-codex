#!/usr/bin/env python3
"""Tool relatorio_contas_a_receber — dossiê HTML de contas a receber por cliente.

Camada FINA: resolve os clientes pedidos, monta o contexto (relatorios/
contas_a_receber/dados.py), renderiza o template (relatorios/templates/
contas_a_receber.html.j2) e salva localmente (export.core).
Editar o conteúdo/visual do relatório = editar o template/CSS ou a camada de
dados — esta tool não muda.
"""
import os
import tempfile
from typing import Any, Dict, List

from app import mcp
from export.core import nome_arquivo_seguro, publicar
from relatorios.render import renderizar
from relatorios.contas_a_receber import dados

LIMITE_CLIENTES_POR_CHAMADA = 5


@mcp.tool()
def relatorio_contas_a_receber(clientes: str, entrega: str = "link") -> Dict[str, Any]:
    """Gera o relatório HTML completo de CONTAS A RECEBER de um ou mais clientes.

    Use quando o usuário pedir "o relatório de contas a receber do cliente X",
    o dossiê de cobrança de um cliente, ou a posição detalhada (vencido +
    a vencer + histórico de pagas) de clientes específicos. O relatório tem
    4 seções: resumo da posição (aging, análise), vencidos nota a nota (com
    dossiê por NF: parcelas pagas/vencidas/a vencer e baixas), análises e KPIs
    de comportamento de pagamento (inclui contas pagas), e contas a vencer
    (cronograma + leitura de risco). Um arquivo HTML por cliente.

    Args:
        clientes: um ou mais clientes separados por vírgula — aceita código
            exato ('CC01400') e/ou parte do nome ('araucaria, jose rene').
            Nome com 2+ candidatos vira pendência no retorno (mostre a lista
            e peça para escolher; nunca adivinhe). Máximo de
            5 relatórios por chamada.
        entrega: 'link' (padrão) salva cada HTML e devolve o caminho local
            por arquivo. 'html' devolve o HTML
            inteiro na resposta (só 1 cliente por chamada — uso local/dev).

    Retorna: {relatorios: [{codigo, nome, url|html, nome_arquivo, posicao:
    {total_devido, total_vencido, total_a_vencer, total_creditos}}],
    pendencias: [{termo, motivo, candidatos}], aviso?}. Cite os números de
    `posicao` na resposta junto do caminho do arquivo.

    Notas: análises de carteira agregada dentro do relatório excluem
    intercompany (grupos 111/119). O arquivo pode conter dados pessoais (LGPD).
    Guarde o arquivo em local seguro.
    """
    if not clientes or not clientes.strip():
        raise ValueError(
            "Informe `clientes`: código exato (ex.: 'CC01400') e/ou parte do nome "
            "(ex.: 'araucaria'), separados por vírgula."
        )
    if entrega not in ("link", "html"):
        raise ValueError("`entrega` deve ser 'link' (arquivo local) ou 'html' (inline).")

    resolvidos, pendencias = dados.resolver_clientes(clientes)

    aviso = None
    if len(resolvidos) > LIMITE_CLIENTES_POR_CHAMADA:
        aviso = (
            f"Pedido tinha {len(resolvidos)} clientes; gerados os "
            f"{LIMITE_CLIENTES_POR_CHAMADA} primeiros. Chame de novo com o restante."
        )
        resolvidos = resolvidos[:LIMITE_CLIENTES_POR_CHAMADA]
    if entrega == "html" and len(resolvidos) > 1:
        raise ValueError("entrega='html' aceita apenas 1 cliente por chamada.")

    relatorios: List[Dict[str, Any]] = []
    falhas: List[Dict[str, Any]] = []
    for c in resolvidos:
        codigo = c["codigo_parceiro"]
        # Degradação parcial: um cliente que falha (query/borda de dado/upload) NÃO
        # descarta os relatórios já gerados dos outros — vira um item em `falhas`.
        try:
            contexto = dados.montar_contexto(codigo)
            html = renderizar("contas_a_receber.html.j2", contexto)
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
                    f"contas_a_receber_{codigo}", c["nome_parceiro"], "html")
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
        except Exception as e:  # noqa: BLE001 — isola a falha do cliente, não da chamada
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
