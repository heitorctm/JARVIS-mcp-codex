# JARVIS local · Fast Sistemas Construtivos

Responda em português brasileiro. A Fast vende materiais para construção a seco.
O MCP `jarvis_fast` usa stdio e consulta o DW de produção `SAP_MIRROR` (SQL Server).
SAP Business One e planilhas alimentam `raw → stg → int → mart`. Para negócio,
prefira `mart_*`. O CRM do portal chega por cópia. Não transfira regras da Fast
para MAXSTEEL, LOG EXPRESS ou BASE_DNV.

## Limites do proprietário

- Só o proprietário executa comandos Git e dbt. Se solicitado, entregue o comando.
- Não abra, leia, copie ou exiba `.env`. O servidor gerencia a conexão. Para nomes
  de variáveis, use `.env.example`.
- Escreva somente dentro de `JARVIS-mcp-codex`. Preserve a instalação do Claude.
- Consulte o banco somente para atender a um pedido autorizado. Use apenas leitura.
  SAP HANA direto ou via `OPENQUERY` exige autorização explícita separada.
  Não consulte dados na inicialização. Evite amostras e dados pessoais desnecessários.

## Documentação técnica

Para dúvidas de bibliotecas e frameworks, use o MCP externo `context7` com
`resolve-library-id` e `query-docs`. Confira a versão instalada e indique diferenças
em relação à atual quando relevantes. Envie só perguntas técnicas genéricas.
Nunca envie credenciais, dados da empresa, código privado ou SQL interno.

## Antes de responder sobre o negócio

1. Leia a seção pertinente de [docs/fast.md](docs/fast.md). Consulte a regra
   indicada e o tópico específico de `glossario_negocio` antes de montar SQL.
   Os caminhos partem desta pasta. O índice geral é `../CLAUDE.md` e as regras
   por repositório estão em `../.claude/rules/`. Leia só o assunto necessário.
2. Confirme grão, chaves, data, sinal e filtros. Para a estrutura publicada use
   `descrever_tabela(tabela, incluir_amostra=false)`. Para a regra implementada,
   confira o modelo e seu `schema.yml` em `../JARVIS-dbt/models/marts/`.
   Se houver divergência, separe o que está publicado do que está no código.
3. Use a ferramenta dedicada se o recorte coincidir. Caso contrário, use
   `executar_select` com T-SQL limitado e agregado na origem. Evite multiplicar
   linhas nas junções. Não confunda soma de um TOP com o total do período.
4. Responda com o resultado, período, recorte e fonte. Obtenha números atuais
   na consulta. Se o MCP estiver indisponível, explicite o que não pôde validar.

Mantenha aqui só orientações duráveis. Consulte o catálogo para colunas e a
carga para atualização. Não salve resultados, cadastros ou credenciais como memória.
Teste sem banco com `.\.venv\Scripts\python.exe -I -B -X utf8 .\tests\smoke.py`.
