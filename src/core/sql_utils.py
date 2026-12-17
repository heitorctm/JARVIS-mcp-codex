#!/usr/bin/env python3
"""Helpers de SQL: validação de identificador, resolução de tabela e o parser
que localiza o SELECT externo para injetar TOP com segurança.

Não substituem o controle de acesso (isso é no banco, por usuário) — são defesa
contra SQL injection nos identificadores interpolados e a lógica de limite de linhas.
"""
import re
from typing import List, Dict, Any

from core.db import execute_query

_IDENT_RE = re.compile(r"^[\w@\$]+$")


def _validar_identificador(nome: str, tipo: str = "identificador") -> None:
    """Valida um identificador (schema/tabela/coluna) antes de interpolar em SQL.

    Não substitui controle de acesso (isso é no banco, por usuário): serve apenas
    como defesa contra SQL injection nos identificadores que são interpolados
    direto na query (não dá pra parametrizar nome de schema/tabela/coluna).
    """
    if not nome or not _IDENT_RE.match(nome):
        raise ValueError(f"{tipo} com caractere inválido: {nome!r}")


def _resolve_table(tabela: str) -> tuple:
    """Resolve 'schema.tabela' OU só 'tabela' para (schema, table_name).

    Contrato uniforme de todas as tools que recebem uma tabela:
    - 'schema.tabela' → usa o schema informado (valida o identificador)
    - 'tabela' sem schema → descobre em quais schemas o nome existe:
        - 0  → erro "não encontrada"
        - 1  → resolve sozinho (mantém a conveniência)
        - 2+ → erro pedindo 'schema.tabela' com as opções (ambiguidade não se
               adivinha; quem chama decide desambiguar ou perguntar ao usuário)

    Levanta ValueError com mensagem clara em qualquer caso de falha.
    """
    if "." in tabela:
        schema, table_name = tabela.split(".", 1)
        _validar_identificador(schema, "Schema")
        _validar_identificador(table_name, "Tabela")
        return schema, table_name

    table_name = tabela
    _validar_identificador(table_name, "Tabela")
    schemas = execute_query(
        """SELECT DISTINCT TABLE_SCHEMA AS s
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?""",
        (table_name,),
    )
    if not schemas:
        raise ValueError(f"Tabela '{table_name}' não encontrada nos schemas permitidos")
    if len(schemas) > 1:
        nomes = sorted(r["s"] for r in schemas)
        raise ValueError(
            f"Tabela '{table_name}' existe em múltiplos schemas ({', '.join(nomes)}). "
            f"Use 'schema.tabela' para desambiguar (ex: '{nomes[0]}.{table_name}')."
        )
    return schemas[0]["s"], table_name


def _is_aggregation_or_set_query(query: str) -> bool:
    """Detecta se a query é uma agregação (sem necessidade de TOP) ou set-op (UNION etc.).

    Heurísticas:
    - Query de set (UNION/INTERSECT/EXCEPT) no nível raiz → não injetar TOP
    - Outer SELECT começa com função agregação → não injetar TOP
    - Já tem TOP, OFFSET, FETCH FIRST → não injetar
    """
    upper = query.upper()

    # Já limita explicitamente
    if re.search(r"\bTOP\s*\(?\s*\d+", upper):
        return True
    if "FETCH FIRST" in upper or re.search(r"\bOFFSET\b", upper):
        return True

    # Heurística simples: a query tem UNION/INTERSECT/EXCEPT em nível "razoável"?
    # Em CTE complexa, envolver em SELECT TOP * FROM (...) quebra.
    if re.search(r"\bUNION\s+ALL\b|\bUNION\b|\bINTERSECT\b|\bEXCEPT\b", upper):
        return True

    # Outer SELECT é só agregação? Detecta "SELECT [DISTINCT] AGG(..."
    # como primeiro elemento.
    agg_pattern = r"(?i)^\s*SELECT\s+(DISTINCT\s+)?(COUNT|SUM|AVG|MIN|MAX|STDEV|VAR)\s*\("
    if re.match(agg_pattern, query.strip()):
        return True

    return False


def _find_outer_select(query: str):
    """Localiza o índice do SELECT externo (depth 0 de parênteses).

    Ignora comentários (-- e /* */), literais string ('...', "..."), e
    identificadores em colchete [...]. Usado pra injetar TOP no SELECT
    "de fora" sem precisar envelopar a query — preserva ORDER BY do usuário,
    funciona com CTE, com DECLARE antes, com comentários no topo etc.

    Retorna o índice do 'S' de SELECT ou None se não achar.

    Antes de varrer, desembrulha parênteses externos que envolvem a query
    INTEIRA — ex.: "(SELECT * FROM t) x". Sem isso, a varredura começaria em
    depth=1 e nunca acharia o SELECT (depth nunca volta a 0 antes dele), o TOP
    não seria injetado e a query rodaria sem teto. O índice retornado é sempre
    relativo à string ORIGINAL (somamos o offset do desembrulho), porque o
    chamador usa o índice pra fatiar a query original.
    """
    n = len(query)

    # Desembrulha parênteses que cercam a query principal, ex.:
    #   "(SELECT ... ) t"  →  varre a partir do SELECT interno.
    # Acha onde o "(" inicial fecha; só desembrulha se DEPOIS do ")" sobra
    # apenas um alias (espaços + identificador), nunca outra cláusula. Assim
    # "(SELECT 1) t" desembrulha, mas "(A) UNION (B)" não — embora este último
    # nem chegue aqui, pois _is_aggregation_or_set_query() barra UNION antes.
    # `offset`/`n` recortam só a janela; o índice retornado segue válido na
    # string original (não recriamos a string).
    offset = 0
    while True:
        inicio = offset
        while inicio < n and query[inicio] in " \t\r\n":
            inicio += 1
        if inicio >= n or query[inicio] != "(":
            break
        # acha o ")" que casa com este "(" inicial
        d = 0
        fecha = -1
        for k in range(inicio, n):
            if query[k] == "(":
                d += 1
            elif query[k] == ")":
                d -= 1
                if d == 0:
                    fecha = k
                    break
        if fecha == -1:
            break
        # o que sobra depois do ")" só pode ser espaços + alias simples
        resto = query[fecha + 1:n].strip()
        if resto and not re.match(r"^(AS\s+)?[\w@\$]+$", resto, re.IGNORECASE):
            break
        offset = inicio + 1   # entra pra dentro do "("
        n = fecha             # ignora o ")" que casa (e o alias depois dele)

    depth = 0
    i = offset
    while i < n:
        c = query[i]
        nxt = query[i + 1] if i + 1 < n else ""

        if c == "-" and nxt == "-":
            j = query.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if c == "/" and nxt == "*":
            j = query.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if c in ("'", '"'):
            quote = c
            j = i + 1
            while j < n:
                if query[j] == quote:
                    # aspas duplicadas = escape em T-SQL
                    if j + 1 < n and query[j + 1] == quote:
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            i = j
            continue
        if c == "[":
            j = query.find("]", i + 1)
            i = n if j == -1 else j + 1
            continue
        if c == "(":
            depth += 1
            i += 1
            continue
        if c == ")":
            depth -= 1
            i += 1
            continue

        if depth == 0 and c in "sS" and query[i:i + 6].upper() == "SELECT":
            before_ok = i == offset or not (query[i - 1].isalnum() or query[i - 1] == "_")
            after_ok = i + 6 >= n or not (query[i + 6].isalnum() or query[i + 6] == "_")
            if before_ok and after_ok:
                return i

        i += 1

    return None


def injetar_top(query: str, limite: int) -> tuple:
    """Injeta `TOP {limite}` no SELECT externo da query, quando aplicável.

    Retorna (query_final, injetou: bool). NÃO injeta — devolve a query só com
    strip()/';' removido e injetou=False — quando:
    - limite <= 0 (sem teto);
    - a query é agregação/set-op (UNION/INTERSECT/EXCEPT) ou já tem TOP/OFFSET/FETCH;
    - o SELECT externo não é localizado (ex.: CTE complexa que envelopar quebraria).

    Encapsula a lógica de teto de linhas compartilhada pelo executar_select (limite
    baixo, padrão 100) e pelo exportar_consulta (limite alto) — inclusive a inserção
    do TOP depois de um DISTINCT.
    """
    if limite <= 0 or _is_aggregation_or_set_query(query):
        return query.strip().rstrip(";"), False

    select_pos = _find_outer_select(query)
    if select_pos is None:
        return query.strip().rstrip(";"), False

    # se vier DISTINCT logo depois, injeta TOP após o DISTINCT
    after_select = query[select_pos + 6:]
    ws_len = len(after_select) - len(after_select.lstrip())
    stripped = after_select.lstrip()
    is_distinct = (
        stripped.upper().startswith("DISTINCT")
        and (len(stripped) == 8 or not (stripped[8].isalnum() or stripped[8] == "_"))
    )
    insert_at = select_pos + 6 + (ws_len + len("DISTINCT") if is_distinct else 0)
    final_query = (query[:insert_at] + f" TOP {limite}" + query[insert_at:]).strip().rstrip(";")
    return final_query, True
