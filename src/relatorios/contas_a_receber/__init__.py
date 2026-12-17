"""Relatório de contas a receber por cliente — camada de dados.

- `dados.py` — queries no mart_financeiro + montagem do contexto do template.
  A geometria dos gráficos vem do módulo compartilhado `relatorios/graficos.py`
  (o SVG é desenhado pelo template).

Template correspondente: `relatorios/templates/contas_a_receber.html.j2`.
Tool consumidora: `tools/relatorio_contas_a_receber.py`.
"""
