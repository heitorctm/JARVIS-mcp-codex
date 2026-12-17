"""Configuração da cópia local da Fast. Nunca procura o projeto do Claude."""
import os
from pathlib import Path

import pyodbc
from dotenv import load_dotenv

# O pooling precisa estar ativo antes da primeira conexão.
pyodbc.pooling = True
RAIZ_PROJETO = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ_PROJETO / ".env")

# Dependências nativas opcionais do PDF, instaladas apenas nesta .venv.
_PANGO = RAIZ_PROJETO / ".venv" / "pango"
if os.name == "nt" and (_PANGO / "fonts.conf").is_file():
    # O carregador CFFI do WeasyPrint 62 também consulta o PATH do processo.
    os.environ["PATH"] = str(_PANGO) + os.pathsep + os.environ.get("PATH", "")
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(_PANGO)
    os.environ["FONTCONFIG_FILE"] = str(_PANGO / "fonts.conf")

SQLSERVER_SERVER = os.getenv("SQLSERVER_SERVER")
SQLSERVER_DATABASE = os.getenv("SQLSERVER_DATABASE")
SQLSERVER_USER = os.getenv("SQLSERVER_USER")
SQLSERVER_PASSWORD = os.getenv("SQLSERVER_PASSWORD")

CONN_STR = (
    f"DRIVER={{ODBC Driver 18 for SQL Server}};"
    f"SERVER={SQLSERVER_SERVER};"
    f"DATABASE={SQLSERVER_DATABASE};"
    f"UID={SQLSERVER_USER};"
    f"PWD={SQLSERVER_PASSWORD};"
    f"TrustServerCertificate=yes;"
    f"LoginTimeout=30;"
) if all((SQLSERVER_SERVER, SQLSERVER_DATABASE, SQLSERVER_USER, SQLSERVER_PASSWORD)) else ""

# ── Teto de consultas simultâneas ao banco ───────────────────────────────────
# As tools são `def` síncronas: o FastMCP roda cada chamada numa thread do pool
# (anyio), então várias tool-calls correm em paralelo. O teto limita quantas
# consultas tocam o banco AO MESMO TEMPO (semáforo em core/db.py::_executar).
# Acima do teto a consulta espera na fila até DB_FILA_ESPERA_S segundos; estourou,
# a tool devolve "Servidor ocupado" sem tocar o banco.
DB_MAX_CONSULTAS = int(os.getenv("MCP_DB_MAX_CONSULTAS", "5"))
DB_FILA_ESPERA_S = int(os.getenv("MCP_DB_FILA_ESPERA_S", "60"))

EXPORT_MAX_ROWS = int(os.getenv("EXPORT_MAX_ROWS", "200000"))
