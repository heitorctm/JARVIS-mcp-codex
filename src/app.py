"""Instância MCP compartilhada pelas ferramentas da Fast."""
import os

# Só config.py pode carregar a configuração local da instalação.
# O FastMCP não deve procurar arquivos de ambiente no diretório do cliente.
os.environ["FASTMCP_ENV_FILE"] = ""

from fastmcp import FastMCP  # noqa: E402


mcp = FastMCP(
    "SAP Mirror DW Explorer",
    instructions=(
        "MCP para exploração e consulta do DW Fast no banco SAP_MIRROR (somente leitura). "
        "Os schemas visíveis dependem da permissão do usuário da conexão no banco "
        "(não há whitelist na aplicação). Os domínios do DW seguem o padrão dbt "
        "raw → stg → int_<dominio> → mart_<dominio>, cobrindo vendas, compras, "
        "financeiro, estoque e comum, além de raw_sap e raw_sharepoint. "
        "Parâmetros opcionais vazios ('' para texto, -1 para número) significam 'não informado'. "
        "Relatórios e exportações são locais. O campo url contém o caminho do arquivo no computador."
    ),
)
