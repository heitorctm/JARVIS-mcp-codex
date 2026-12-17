"""Valida o MCP local sem carregar credenciais ou conectar ao SQL Server."""
import asyncio
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
TEMP = RAIZ / ".venv" / "temp-jarvis"
TEMP.mkdir(exist_ok=True)
# Tanto o cliente quanto o servidor de teste ignoram os arquivos de ambiente.
AMBIENTE = {
    "PYTHON_DOTENV_DISABLED": "1",
    "FASTMCP_ENV_FILE": "",
    "FASTMCP_HOME": str(TEMP / "fastmcp"),
    "PYTHONDONTWRITEBYTECODE": "1",
    "TEMP": str(TEMP),
    "TMP": str(TEMP),
    "TMPDIR": str(TEMP),
}
os.environ.update(AMBIENTE)
for chave in ("SQLSERVER_SERVER", "SQLSERVER_DATABASE", "SQLSERVER_USER",
              "SQLSERVER_PASSWORD", "EXPORT_PDF_LOGO_PATH", "EXPORT_SHAREPOINT_FOLDER_URL"):
    os.environ.pop(chave, None)
sys.path.insert(0, str(RAIZ / "src"))

import server
from fastmcp import Client
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openpyxl import load_workbook
from relatorios.render import _ambiente

CASOS = {
    "analisar_relacionamentos": {},
    "buscar_coluna": {"termo": "id"},
    "comparar_schemas": {"tabela_a": "teste.a", "tabela_b": "teste.b"},
    "compras": {},
    "descrever_tabela": {"tabela": "teste.a"},
    "disponibilidade_estoque": {"filtro_item": "TESTE"},
    "estoque": {"filtro_deposito": "TESTE"},
    "executar_select": {"query": "SELECT id FROM teste.a", "limite": 2},
    "exportar_consulta": {"query": "SELECT id FROM teste.a"},
    "faturamento": {},
    "financeiro": {},
    "fiscal_saida": {},
    "glossario_negocio": {"topico": "margem"},
    "identificar_loja": {"nome": "Teste"},
    "identificar_vendedor": {"nome": "Teste"},
    "listar_schemas_tabelas": {},
    "margem": {},
    "meus_orcamentos": {"codigo_funcionario": 1},
    "meus_pedidos": {"codigo_funcionario": 1},
    "minhas_vendas": {"codigo_funcionario": 1},
    "pedidos_compra_abertos": {},
    "relatorio_comissoes": {"vendedores": "1", "competencia": "10/2026"},
    "relatorio_contas_a_pagar": {"fornecedores": "Teste"},
    "relatorio_contas_a_receber": {"clientes": "Teste"},
    "relatorio_despesas": {"lojas": "Teste", "competencia": "10/2026"},
    "relatorio_dre_loja": {"competencia": "10/2026"},
    "saidas_vendas": {},
    "vagas": {},
    "validar_chave_unica": {"tabela": "teste.a", "colunas": ["id"]},
    "vendas_loja": {"codigo_loja": "01"},
}


def simular_sql(conexao, query, params, timeout):
    sql = " ".join(query.split())
    if "FROM teste.a" in sql:
        return [{"id": 1}, {"id": 2}]
    if "AS chaves_distintas" in sql:
        return [{"total_linhas": 2, "chaves_distintas": 2}]
    if "FROM INFORMATION_SCHEMA.COLUMNS" in sql:
        return [{"coluna": "id", "tipo": "int", "column_name": "id", "data_type": "int"}]
    if "AS faturamento FROM mart_vendas.fato_vendas" in sql:
        return [{"faturamento": 123.45}]
    if "FROM mart_financeiro.fato_dre_lojas f" in sql:
        return [dict(
            grupo_dre="receita_liquida", linha_dre="receita_bruta", ordem_linha_dre=1,
            conta_contabil="1", nome_conta="Teste", conta_razao="1",
            gaveta_grupo="1 Teste", gaveta_subgrupo="1.1 Teste", eh_estimativa="nao",
            codigo_compra_ordem="CO_TESTE", nome_compra_ordem="Teste",
            codigo_centro_custo="CC_TESTE", nome_centro_custo="Teste",
            valor=100, base=0, qtd=1,
        )]
    # Cadastros fictícios sem movimento para exercitar os outros quatro HTMLs.
    if sql.startswith("SELECT codigo_parceiro, nome_parceiro, codigo_grupo"):
        return [dict(codigo_parceiro="TESTE", nome_parceiro="Parceiro Teste", codigo_grupo=1,
                     nome_grupo="Teste", cpf_cnpj_crd7=None)]
    if sql.startswith("SELECT codigo_funcionario, nome_funcionario, nome_completo_sap"):
        return [dict(codigo_funcionario=1, nome_funcionario="Vendedor Teste",
                     nome_completo_sap="Vendedor Teste", nome_loja_atual="Teste", tem_eventos="nao")]
    if sql.startswith("SELECT codigo_loja, nome_loja FROM mart_comum.dim_loja"):
        return [dict(codigo_loja="01", nome_loja="Loja Teste")]
    if re.match(r"SELECT (COUNT|COALESCE|MIN|SUM|MAX)\(", sql) and "GROUP BY" not in sql:
        return [{k: None if "emissao" in k or "vencimento" in k else 0
                 for k in re.findall(r"\bAS (\w+)", sql, re.I)}]
    return []


async def testar_stdio():
    config = tomllib.loads((RAIZ / ".codex/config.toml").read_text(encoding="utf-8"))
    cfg = config["mcp_servers"]["jarvis_fast"]
    assert Path(cfg["cwd"]).resolve() == RAIZ
    assert Path(cfg["command"]) == RAIZ / ".venv/Scripts/python.exe"
    assert cfg["args"] == ["-X", "utf8", "src/server.py"]
    processo = StdioServerParameters(
        command=cfg["command"], args=cfg["args"], cwd=cfg["cwd"], env=AMBIENTE,
    )
    async with stdio_client(processo) as (leitura, escrita):
        async with ClientSession(leitura, escrita) as sessao:
            await sessao.initialize()
            lista = await sessao.list_tools()
            assert {t.name for t in lista.tools} == set(CASOS)
            for nome in ("glossario_negocio", "analisar_relacionamentos"):
                resposta = await sessao.call_tool(nome, CASOS[nome])
                assert not resposta.isError and resposta.content, nome
    print("stdio OK: conexão, catálogo e duas ferramentas independentes do banco.")


async def testar_ferramentas(saida):
    for arquivo in _ambiente().list_templates():
        _ambiente().get_template(arquivo)
    async with Client(server.mcp) as cliente:
        dados = {}
        for nome, argumentos in CASOS.items():
            dados[nome] = (await cliente.call_tool(nome, argumentos)).data
            assert dados[nome] is not None, nome
        assert dados["glossario_negocio"]["topico"] == "margem"
        assert dados["analisar_relacionamentos"]["total_relacionamentos"] > 0
        assert dados["validar_chave_unica"]["eh_unica"]
        assert dados["comparar_schemas"]["compativel_para_union"]
        assert dados["executar_select"]["query_executada"] == "SELECT TOP 2 id FROM teste.a"
        assert dados["faturamento"]["resumo"]["total_faturamento"] == 123.45
        dre = dados["relatorio_dre_loja"]["relatorio"]
        assert dre["totais"]["resultado"] == 100
        assert "CO_TESTE" in (saida / dre["nome_arquivo"]).read_text(encoding="utf-8")
        for nome in ("comissoes", "contas_a_pagar", "contas_a_receber", "despesas"):
            resultado = dados["relatorio_" + nome]
            assert resultado["total_gerados"] == 1 and not resultado.get("falhas"), nome
        paginas = list(saida.glob("*.html"))
        assert len(paginas) == 5
        assert all("</html>" in p.read_text(encoding="utf-8").lower() for p in paginas)
        print(f"{len(dados)} ferramentas OK com banco simulado, inclusive casos sem resultados.")

        xlsx = dados["exportar_consulta"]
        assert Path(xlsx["url"]) == saida / xlsx["nome_arquivo"]
        planilha = load_workbook(xlsx["url"], read_only=True)
        try:
            assert list(planilha.active.values) == [("id",), (1,), (2,)]
        finally:
            planilha.close()
        csv = await cliente.call_tool("exportar_consulta", {
            **CASOS["exportar_consulta"], "formato": "csv",
        })
        assert (saida / csv.data["nome_arquivo"]).read_text(encoding="utf-8-sig").splitlines() == ["id", "1", "2"]
        pdf = await cliente.call_tool("estoque", {**CASOS["estoque"], "exportar_pdf": True})
        arquivo_pdf, = saida.glob("*.pdf")
        assert str(arquivo_pdf) in pdf.data and arquivo_pdf.read_bytes().startswith(b"%PDF-")
        print("Arquivos locais OK: Excel, CSV, cinco relatórios HTML e PDF de estoque.")


async def main():
    async with asyncio.timeout(90):
        await testar_stdio()
        with (
            tempfile.TemporaryDirectory(dir=TEMP) as pasta,
            patch("export.core.RAIZ_PROJETO", Path(pasta)),
            patch("pyodbc.connect", side_effect=AssertionError("Acesso ao banco bloqueado")) as conectar,
            patch("core.db._executar", simular_sql),
        ):
            await testar_ferramentas(Path(pasta))
            conectar.assert_not_called()


if __name__ == "__main__":
    asyncio.run(main())
