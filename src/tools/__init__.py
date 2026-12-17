# Subpacote de tools. Vazio de propósito: o registro das tools acontece quando
# server.py importa cada módulo (1 arquivo por tool: executar_select, faturamento,
# estoque…), disparando
# os decoradores @mcp.tool(). Não importar nada aqui evita import circular.
