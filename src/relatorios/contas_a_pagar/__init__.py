"""Relatório de contas a pagar por fornecedor — camada de dados.

- `dados.py` — queries no mart_financeiro + montagem do contexto do template.
  A geometria dos gráficos vem do módulo compartilhado `relatorios/graficos.py`
  (o SVG é desenhado pelo template).

É o espelho do relatório de contas a receber, do lado PASSIVO: "vencido" aqui
significa que NÓS estamos em atraso com o fornecedor, "a vencer" é o cronograma
de desembolso futuro e "créditos" são a nossa moeda com ele (devoluções e
pagamentos não aplicados) — a abater antes de pagar.

Template correspondente: `relatorios/templates/contas_a_pagar.html.j2`.
Tool consumidora: `tools/relatorio_contas_a_pagar.py`.
"""
