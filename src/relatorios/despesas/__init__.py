"""Relatório de despesas por loja — camada de dados.

- `dados.py` — queries no mart_financeiro.wide_despesas (braço 'nota') +
  mart_comum.dim_loja e montagem do contexto do template. A geometria dos
  gráficos vem do módulo compartilhado `relatorios/graficos.py` (o SVG é
  desenhado pelo template).

Template correspondente: `relatorios/templates/despesas.html.j2`.
Tool consumidora: `tools/relatorio_despesas.py`.
"""
