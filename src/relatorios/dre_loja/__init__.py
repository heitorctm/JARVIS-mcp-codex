"""Relatório da DRE gerencial da Fast — dados (V6, 19/11/2026).

- `dados.py` — a DRE completa do mês (mart_financeiro.fato_dre_lojas somada por
  conta × compra ordem × centro de custo) e o drill até o documento
  (fato_dre_lojas_detalhe, com o nº e o cliente da NF de mart_vendas.fato_vendas
  e mart_financeiro.fato_contas_a_receber), montados em contexto + ilha de
  dados para os filtros de compra ordem e centro de custo da página.

Template correspondente: `relatorios/templates/dre_loja.html.j2`.
Tool consumidora: `tools/relatorio_dre_loja.py`.
"""
