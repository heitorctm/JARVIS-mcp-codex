# JARVIS-mcp-codex

Servidor MCP local da Fast para o Codex no Windows. O processo usa `stdio`,
com as 30 ferramentas da variante Fast completa, incluindo
`validar_chave_unica` e `comparar_schemas`. O Codex inicia o Python da
`.venv` deste projeto. A instalação do Claude é independente.

## Compatibilidade com as marts da Fast

O relatório de comissões lê `mart_vendas.fato_comissoes_eventos` para o valor original e
os totais de cada evento por NF. Os itens permanecem em `mart_vendas.fato_comissoes`.
Atualize o projeto dbt antes de ativar esta versão do servidor. Os relatórios de contas a pagar e a receber
somam todas as parcelas de dívida em aberto do primeiro dia a vencer. O catálogo omite a
estimativa de linhas das views sem partição própria.

## Ativar nesta máquina

1. Use um login do SQL Server com permissão **somente de leitura**. As permissões
   do login determinam os dados acessíveis. O nome da ferramenta
   `executar_select` e a aplicação de `TOP` não impedem escritas no banco.
2. Crie manualmente o arquivo `.env` na raiz desta cópia, seguindo
   [o modelo sem credenciais](.env.example). Preencha `SQLSERVER_SERVER`,
   `SQLSERVER_DATABASE`, `SQLSERVER_USER` e `SQLSERVER_PASSWORD`. Mantenha
   a senha fora do chat e do arquivo de configuração do Codex.
3. Conecte-se à rede ou VPN que dá acesso ao banco.
4. Abra **C:\fast\repos_exemplos\JARVIS-mcp-codex** como projeto confiável
   no Codex e inicie uma nova conversa. Se necessário, reinicie a extensão.
   O servidor `jarvis_fast` está definido em [.codex/config.toml](.codex/config.toml)
   apenas para este projeto. Abrir a pasta pai não carrega as configurações
   dos projetos filhos.
5. Para conferir o MCP sem usar o banco, peça “Use jarvis_fast para consultar
   o tópico margem do glossário”. Para verificar a conexão, peça “Use
   jarvis_fast para executar apenas SELECT 1 AS ok”. Esse segundo teste
   não verifica todas as permissões de leitura.

Se alterar as credenciais, reinicie o servidor MCP. O processo lê apenas o
`.env` desta cópia na inicialização. Variáveis já definidas no ambiente
do processo têm precedência. As ferramentas sem SQL funcionam mesmo com
as quatro variáveis de conexão ausentes.

## Arquivos e dados

As exportações Excel e CSV, o PDF de estoque e os relatórios HTML são
gravados na raiz do projeto. O campo `url` contém o caminho local. Os
relatórios aceitam também `entrega="html"` nos mesmos casos da Fast original.
Não há servidor HTTP ou upload para o SharePoint. Os resultados das ferramentas
são devolvidos ao cliente MCP e podem fazer parte da conversa.

Guarde os relatórios em local seguro. A configuração de exclusão cobre
`.env`, `.venv` e as extensões de saída na raiz. Evite mover arquivos de
dados para pastas versionadas.

## Teste sem banco

Na raiz do projeto, execute no PowerShell:

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 .\tests\smoke.py
```

O teste desativa o carregamento de credenciais. Inicia o servidor pelo comando
do Codex, confere o catálogo e chama o glossário e o mapa de relacionamentos
por `stdio`. Em seguida, usa um cliente em memória e simula o SQL para
exercitar as 30 ferramentas, inclusive respostas vazias e a criação dos
cinco HTMLs, do PDF, do CSV e da planilha. Os arquivos temporários ficam
na `.venv`. O teste não valida SQL, permissões ou valores do banco real.

## Recriar o ambiente em outro Windows x64

Use Python 3.13, uv e ODBC Driver 18 for SQL Server. Ajuste `command` e
`cwd` em `.codex/config.toml` se a pasta do projeto mudar.

```powershell
uv venv --python 3.13 .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe .\scripts\preparar_pdf.py
```

O último comando baixa o [pacote oficial do WeasyPrint para Windows](https://github.com/Kozea/WeasyPrint/releases/tag/v70.0),
valida o SHA-256 e extrai as bibliotecas nativas para `.venv\pango`.
A versão Python do WeasyPrint permanece a da Fast, definida em
`requirements.txt`. O caminho das DLLs só é configurado no processo do MCP.
