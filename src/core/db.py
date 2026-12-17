#!/usr/bin/env python3
"""Acesso ao banco — execução de query parametrizada e cura de erro do pyodbc.

Único ponto que abre conexão — por isso o teto de consultas simultâneas
(_SEMAFORO_DB) mora aqui. O pooling do ODBC (ligado em config.py) faz o
close() devolver a conexão ao pool em vez de destruí-la.

Dois modos de uso:
- `execute_query(...)` (módulo): conexão global do servidor (CONN_STR do config).
- `Database(conn_str)`: instância com conexão DEDICADA (outro usuário/credencial),
  ex.: o usuário restrito de comissões. Mesma lógica, mesma cura de erro.
"""
import re
import threading
from typing import List, Dict, Any, Optional

import pyodbc

from config import CONN_STR, DB_FILA_ESPERA_S, DB_MAX_CONSULTAS

# Teto de consultas SIMULTÂNEAS ao banco (config: MCP_DB_MAX_CONSULTAS). As tools
# rodam em threads; quem passa do teto espera em _executar até DB_FILA_ESPERA_S e
# então falha com "Servidor ocupado", sem abrir conexão. O slot vale por QUERY:
# tool que faz várias consultas pega e devolve o slot a cada uma, intercalando com
# as demais. BoundedSemaphore: um release() a mais estoura ValueError em vez de
# alargar o teto em silêncio.
_SEMAFORO_DB = threading.BoundedSemaphore(DB_MAX_CONSULTAS)


def parse_pyodbc_error(error_msg: str) -> str:
    """Extrai a mensagem útil de um erro pyodbc, removendo o ruído de driver/state.

    Erros típicos vêm como:
        ('42S22', "[42S22] [Microsoft][ODBC Driver 18 for SQL Server]
         [SQL Server]Invalid column name 'Code'. (207) (SQLExecDirectW); ...")

    Esta função retorna só "Invalid column name 'Code'".
    """
    match = re.search(r"\[SQL Server\]([^\(;\"\']+?)(?:\s*\(\d+\)|;|\"|\'|$)", error_msg)
    if match:
        return match.group(1).strip().rstrip(".")
    # Fallback: pega o trecho após o último ']'
    if "]" in error_msg:
        return error_msg.rsplit("]", 1)[-1].strip()
    return error_msg


def _executar(conn_str: str, query: str, params: tuple, timeout: int) -> List[Dict[str, Any]]:
    """Miolo compartilhado: conecta, executa, materializa lista de dicts e cura erro.

    Guardado por _SEMAFORO_DB: no máximo DB_MAX_CONSULTAS consultas ao mesmo tempo.
    """
    if not conn_str:
        raise RuntimeError(
            "Conexão local não configurada. Defina SQLSERVER_SERVER, SQLSERVER_DATABASE, "
            "SQLSERVER_USER e SQLSERVER_PASSWORD na instalação do JARVIS-mcp-codex."
        )
    if not _SEMAFORO_DB.acquire(timeout=DB_FILA_ESPERA_S):
        raise Exception(
            f"Servidor ocupado: o teto de {DB_MAX_CONSULTAS} consultas simultâneas foi "
            f"atingido e a fila não liberou em {DB_FILA_ESPERA_S}s. Tente novamente em instantes."
        )
    conn = cursor = None
    try:
        # autocommit=True: workload é somente leitura — evita transação implícita
        # segurando lock/versão de linha à toa. Não altera o resultado de SELECT.
        conn = pyodbc.connect(conn_str, autocommit=True)
        # Teto de tempo POR QUERY (em segundos). É propriedade da conexão, não da
        # CONN_STR — LoginTimeout só cobre o handshake de login, não a execução.
        # Sem isto, uma query pesada (table scan em tabela gigante, WAITFOR,
        # cross join acidental) bloquearia execute() indefinidamente, travando o
        # servidor MCP. Ao estourar, o driver aborta e devolve erro.
        conn.timeout = timeout
        cursor = conn.cursor()
        cursor.execute(query, params)
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    except pyodbc.Error as e:
        raise Exception(f"Erro SQL: {parse_pyodbc_error(str(e))}")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        _SEMAFORO_DB.release()


def execute_query(
    query: str, params: tuple = (), timeout: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Executa uma query parametrizada na conexão global e retorna lista de dicts.

    Erros do pyodbc são curados (mensagem reduzida) antes de propagar.
    `timeout` (segundos) substitui o teto padrão de 300s quando informado.
    """
    return _executar(CONN_STR, query, params, 300 if timeout is None else timeout)


class Database:
    """Executor de query com conexão DEDICADA (conn string própria).

    Para casos em que a credencial NÃO é a global do servidor — ex.: o usuário
    restrito de comissões. Mesma lógica do execute_query de módulo: connect com
    a conn_str da instância, autocommit, fetch para lista de dicts e cura de
    erro via parse_pyodbc_error.
    """

    def __init__(self, conn_str: str, default_timeout: int = 300):
        self.conn_str = conn_str
        self.default_timeout = default_timeout

    def execute_query(
        self, query: str, params: tuple = (), timeout: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Executa uma query parametrizada e retorna lista de dicts (mesma semântica do módulo)."""
        return _executar(
            self.conn_str, query, params,
            self.default_timeout if timeout is None else timeout,
        )
