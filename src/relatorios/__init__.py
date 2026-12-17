"""Relatórios HTML do JARVIS — motor de template + módulos de dados por relatório.

Arquitetura em camadas (o HTML NUNCA vive em código Python):

- `render.py`            — motor Jinja2 (agnóstico de relatório): carrega os templates
                           de `templates/` e registra os filtros pt-BR (moeda, num,
                           pct, datas). Editar o VISUAL de um relatório = editar o
                           template/CSS; este pacote e as tools não mudam.
- `graficos.py`          — GEOMETRIA pura dos gráficos, compartilhada por todos os
                           relatórios (posições/cores/rotulos em dicts) — nenhuma tag
                           SVG aqui; quem desenha é a macro do template.
- `templates/`           — os relatórios em si (`*.html.j2`), o CSS (`_estilos.css`)
                           e as macros compartilhadas (`_graficos.html.j2` desenha os
                           SVGs a partir de geometria pura; `_componentes.html.j2`
                           tem tiles/chips/strip).
- `<relatorio>/dados.py` — camada de DADOS de cada relatório: queries parametrizadas
                           no DW + montagem do contexto (dict) que o template consome.

Relatórios: `contas_a_receber/` (dossiê de cobrança por cliente),
`contas_a_pagar/` (dossiê de fornecedor — o espelho, lado passivo),
`comissoes/` (comissão por vendedor) e `despesas/` (despesas por loja, com
previsão recorrente+variável). Comissões e despesas usam o shape 1 ARQUIVO POR
CHAMADA (capa com ranking + seção colapsável por entidade); receber/pagar
geram 1 arquivo por parceiro.

Fluxo de uma tool de relatório (ex.: tools/relatorio_contas_a_receber.py):
    contexto = dados.montar_contexto(codigo)     # queries -> dict
    html = render.renderizar("contas_a_receber.html.j2", contexto)
    export.core.publicar(arquivo_html) -> caminho local
"""
