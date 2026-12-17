#!/usr/bin/env python3
"""DW Fast completo para o Codex local. O único transporte é stdio."""
import sys

from app import mcp

# Cada import registra uma ferramenta por meio de @mcp.tool().
import tools.listar_schemas_tabelas  # noqa: F401
import tools.descrever_tabela  # noqa: F401
import tools.executar_select  # noqa: F401
import tools.analisar_relacionamentos  # noqa: F401
import tools.buscar_coluna  # noqa: F401
import tools.faturamento  # noqa: F401
import tools.margem  # noqa: F401
import tools.estoque  # noqa: F401
import tools.financeiro  # noqa: F401
import tools.compras  # noqa: F401
import tools.fiscal_saida  # noqa: F401
import tools.rh  # noqa: F401
import tools.glossario_tool  # noqa: F401
import tools.exportar  # noqa: F401
import tools.relatorio_contas_a_receber  # noqa: F401
import tools.relatorio_contas_a_pagar  # noqa: F401
import tools.relatorio_comissoes  # noqa: F401
import tools.relatorio_despesas  # noqa: F401
import tools.relatorio_dre_loja  # noqa: F401
import tools.identificar_vendedor  # noqa: F401
import tools.identificar_loja  # noqa: F401
import tools.minhas_vendas  # noqa: F401
import tools.meus_orcamentos  # noqa: F401
import tools.meus_pedidos  # noqa: F401
import tools.vendas_loja  # noqa: F401
import tools.pedidos_compra_abertos  # noqa: F401
import tools.saidas_vendas  # noqa: F401
import tools.disponibilidade_estoque  # noqa: F401
import tools.validar_chave_unica  # noqa: F401
import tools.comparar_schemas  # noqa: F401


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    mcp.run(transport="stdio", show_banner=False)
