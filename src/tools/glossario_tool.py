#!/usr/bin/env python3
"""Tool de glossário: regras canônicas de negócio do DW Fast.

Serve via MCP as regras que governam o consumo correto das marts (curva VAB,
filtros do BI, sinais, custo placeholder, margem, grão dos fatos) — para clientes
sem o KB do Copilot injetado. Dado puro em src/glossario.py.
"""
from typing import Dict, Any

from app import mcp
from core.glossario import GLOSSARIO_NEGOCIO


@mcp.tool()
def glossario_negocio(topico: str = "") -> Dict[str, Any]:
    """Regras canônicas de negócio do DW Fast (como consumir as marts corretamente).

    Use ANTES de montar SQL sobre as marts quando a pergunta envolver: faturamento
    líquido, devolução/estorno, curva VAB, varejo/atacado, margem, valor de estoque,
    filtros do BI ou grão/chave dos fatos. Evita reinventar fórmula/filtro e errar.

    Args:
        topico: vazio ('') retorna o índice + todos os verbetes. Ou um tópico específico:
            'vab', 'filtros_bi', 'sinais', 'placeholders', 'margem', 'kit_carga', 'grao',
            'despesas', 'contas_a_receber', 'contas_a_pagar' (índice completo em
            `topicos_disponiveis`).

    Cada verbete traz `titulo`, `regra` e `fonte` (o modelo/coluna dbt que é a fonte
    da verdade — consulte-o via descrever_tabela para o detalhe completo).
    """
    if topico:
        chave = topico.strip().lower()
        verbete = GLOSSARIO_NEGOCIO.get(chave)
        if not verbete:
            return {
                "erro": f"Tópico '{topico}' não encontrado.",
                "topicos_disponiveis": sorted(GLOSSARIO_NEGOCIO.keys()),
            }
        return {"topico": chave, **verbete}

    return {
        "topicos_disponiveis": sorted(GLOSSARIO_NEGOCIO.keys()),
        "glossario": GLOSSARIO_NEGOCIO,
        "observacao": (
            "Espelho curado das regras canônicas; a fonte da verdade é o dbt (campo `fonte` "
            "de cada verbete). Use descrever_tabela para a documentação completa de cada modelo."
        ),
    }
