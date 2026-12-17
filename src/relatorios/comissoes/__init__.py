"""Relatório de comissões por vendedor — camada de dados.

- `dados.py` — queries na mart_vendas.fato_comissoes (+ espelhos mart
  wide_comissao_clawback e dim_comissao_taxa) e montagem do contexto do template.
  A geometria dos gráficos vem do módulo compartilhado `relatorios/graficos.py`
  (o SVG é desenhado pelo template).

Diferente dos relatórios de contas a receber/pagar (1 arquivo por parceiro),
este gera 1 ARQUIVO POR CHAMADA: capa com ranking + 1 seção colapsável por
vendedor + NFs colapsáveis (decisão de 29/07/2026 — loja inteira em 1 link).

Template correspondente: `relatorios/templates/comissoes.html.j2`.
Tool consumidora: `tools/relatorio_comissoes.py`.
"""
