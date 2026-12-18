# Fast · consulta por assunto

Os arquivos de regras abaixo ficam em `../.claude/rules/fast/`, a partir da
raiz do MCP. Use o índice atualizado em `../CLAUDE.md` para achar outras fontes.
Se os repositórios irmãos não estiverem disponíveis, consulte as descrições
publicadas no DW e indique qualquer regra que ainda precise de confirmação.

## Vendas, metas e margem

Leia `dominios.md`. Tópicos do glossário: `sinais`, `grao`, `filtros_bi`,
`kit_carga`, `metas`, `vab` e `margem`.

- Faturamento líquido é `SUM(total_linha)` em `mart_vendas.fato_vendas` por
  `data` (TaxDate). NF, estorno e devolução já têm sinal. Excluir a NF cancelada
  isoladamente distorce a soma. Cada linha é um item. Para contar documentos,
  use `id_documento`, pois `doc_entry` se repete entre tipos.
- `kit_carga` identifica a carga. `recorte` classifica o negócio considerando
  loja, kit e mês. A ferramenta `faturamento` filtra por kit. Para comparar
  com metas, alinhe período, canal e loja e agregue cada fato antes da junção.
  A curva VAB vem de `mart_comum.dim_item.grupo_vab`.
- Margem de contribuição usa custo do dia na venda e custo atual no orçamento.
  Some `margem_contribuicao_valor` e confira a cobertura de margem antes de
  interpretar o percentual. Não some percentuais das linhas.
- Comissão segue caixa por `data_evento`. Prefira `relatorio_comissoes`.
  Na `fato_comissoes`, a comissão devida usa `eh_intercompany='nao'`.

## Orçamentos e CRM

Leia `dominios.md` e `../.claude/rules/portal_crm/contrato-com-a-fast.md`.

- Em `mart_vendas.fato_orcamentos`, compare lojas por `codigo_loja_documento`.
  `codigo_loja` é do vendedor. `id_nf_venda` indica conversão. Para o líquido
  gerado, agrupe as vendas por `id_orcamento_cadeia` antes de ligar ao orçamento.
- Consulte `mart_portal_crm.leads_atendimento` mesmo se o glossário não tiver
  `crm_leads`. Etapas e produtos podem repetir `id_card`. O número do SAP no
  card liga por `TRY_CAST(... AS int) = numero_documento`. Para a primeira nota,
  use `numero_primeira_nota_sap` e `tipo_documento='nf'`. Evite juntar itens
  da nota diretamente com etapas ou produtos do lead.

## Estoque, compras, fiscal e RH

Leia `dominios.md` e, para divergências, `armadilhas.md`.

- Estoque atual em `mart_estoque.fato_estoque` por item e depósito. Histórico de
  valor em `fato_posicao_estoque_diaria` por dia e depósito. Não deduza loja
  de venda ou compra pelo depósito. Confira `estoque_saude`, `estoque_posicao_diaria`
  e `placeholders` para distinguir valor a custo XML e custo SAP.
- Saídas físicas em `mart_estoque.fato_movimentacao_estoque` por `data_movimento`.
  Some `quantidade_saida` por item, unidade, depósito e categoria. Separe as
  transferências internas. Para o fluxo líquido some `variacao_fisica`.
  Consulte `estoque_movimentacao` no glossário.
- Compras em `mart_compras.fato_compras` por `data_competencia`. A devolução já
  abate. Confira as flags comercial e intercompany. Para impostos de saída use
  `mart_fiscal.fato_nf_saida` e `fiscal_saida`. A emissão fiscal usa `data` (DocDate).
- Vagas em `mart_rh.wide_vagas`, uma por `id_vaga`. Consulte `vagas_rh`.

## Financeiro e DRE

Leia `dominio-financeiro.md` ou `dre-por-loja.md`. Tópicos: `contas_a_receber`,
`contas_a_pagar`, `posicao_cliente`, `despesas`, `dre_loja`. Schema `mart_financeiro`.

- Carteira por parcela em `fato_contas_a_receber` ou `fato_contas_a_pagar`.
  Confira `status_parcela`, `classe_titulo` e o sinal de `saldo_aberto`.
  Agregue as baixas antes de cruzar com os títulos. A ferramenta `financeiro`
  consulta o razão por `data` (RefDate). Para competência da linha no razão,
  use `fato_lancamentos_contabeis.data_documento`.
- Despesa por loja em `wide_despesas` com `SUM(valor)` e `tipo_registro='nota'`.
  O braço `sem_nota` não tem loja. Operacional usa `categoria_despesa='operacional'`.
- Prefira `relatorio_dre_loja` para a DRE completa por competência. Compra ordem
  (CO) e centro de custo (CC) são dimensões distintas. CO não é pedido de compra.
  O relatório já inclui os rateios. Em SQL, `fato_dre_rateios` fica separada de
  `fato_dre_lojas`. Só entram linhas com `situacao='atribuida'`. O mês não tem ano.

## Posição em uma data de corte

Consulte `historicos` no glossário e confirme a publicação das views sem amostras.
As versões começam na primeira captura de cada fonte. Uma correção tardia aparece
quando detectada. Use o horário de Brasília do SQL Server. Antes de agregar ou
juntar, aplique a cada histórico o mesmo corte com
`observado_desde <= @corte AND (observado_ate > @corte OR observado_ate IS NULL)`.

- `mart_estoque.historico_estoque` guarda a posição por item e depósito.
- `mart_vendas.historico_pedidos_venda` e `mart_compras.historico_pedidos_compra`
  incluem cancelamentos e distinguem as linhas por `doc_entry` e `numero_linha`.
  Em `mart_vendas.historico_orcamentos`, confira a validade e conte o total SAP
  uma vez por cabeçalho.
- Em `mart_financeiro.historico_carteira_parcelas`, separe `lado_financeiro='pagar'`
  de `lado_financeiro='receber'` antes de somar saldos.
- No `mart_comum`, use `historico_item` e `historico_parceiro` para atributos,
  `historico_precos_lista` para preços por item e lista (exceto XML 178) e
  `historico_lista_preco` para a lista base e o fator BDI.

## Atualização e diagnóstico

Para rastrear uma divergência, localize o modelo em `dbt.md` e a origem em
`extract-sap.md` ou `extract-sharepoint.md`. Confira `airflow.md` para a
cadência e valide a última carga efetiva quando relevante. Horário previsto
não prova atualização. Em problemas de integração, consulte `visao-geral.md`,
`riscos-operacionais.md` e `mcp-e-agentes.md`. Esta cópia usa arquivos locais,
inclusive quando a ferramenta chama o campo de retorno de `url`.
