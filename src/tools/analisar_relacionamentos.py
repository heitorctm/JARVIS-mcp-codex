#!/usr/bin/env python3
"""Tool analisar_relacionamentos — mapa lógico de FKs do DW (mantido à mão).

Nenhuma regra de negócio além do dado puro de core/relacionamentos.py.
Assinatura e docstring byte-idênticas ao monólito (o conector do Copilot Studio
depende do schema exato).
"""
from typing import List, Dict, Any

from app import mcp
from core.relacionamentos import RELACIONAMENTOS_DW


@mcp.tool()
def analisar_relacionamentos(tabela: str = "") -> Dict[str, Any]:
    """Lista relacionamentos lógicos conhecidos do DW Fast.

    Args:
        tabela: 'schema.tabela' ou só 'tabela' (filtra por nome). Vazio ('') → todos.

    Importante: o DW espelha o SAP e não tem FK declarada no banco. Esta tool
    retorna o MAPA LÓGICO de relacionamentos mantido manualmente (raw → cadastros
    + star schemas das marts).
    """
    if not tabela:
        relacionamentos = RELACIONAMENTOS_DW
    else:
        termo = tabela.lower()
        relacionamentos = [
            r for r in RELACIONAMENTOS_DW
            if termo in r["origem"].lower() or termo in r["destino"].lower()
        ]

    if not relacionamentos:
        return {
            "mensagem": f"Nenhum relacionamento encontrado para '{tabela}'",
            "relacionamentos": [],
        }

    # Constroi mapa origem → destinos pra navegação rápida
    mapa: Dict[str, List[Dict[str, str]]] = {}
    for rel in relacionamentos:
        origem_tabela = ".".join(rel["origem"].split(".")[:2])
        mapa.setdefault(origem_tabela, []).append({
            "via_coluna": rel["origem"].split(".")[-1],
            "destino": rel["destino"],
            "descricao": rel["descricao"],
        })

    return {
        "total_relacionamentos": len(relacionamentos),
        "relacionamentos": relacionamentos,
        "mapa_por_tabela": mapa,
    }
