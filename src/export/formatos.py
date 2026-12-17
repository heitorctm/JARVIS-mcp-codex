#!/usr/bin/env python3
"""Escritores de arquivo por FORMATO (eixo tabular da exportação).

Cada escritor tem a assinatura comum
    escrever(linhas, colunas, caminho, titulo) -> None
onde `linhas` é a lista de dicts vinda do execute_query, `colunas` a ordem das
colunas, `caminho` o arquivo local a gerar e `titulo` um rótulo opcional.

Registry FORMATOS: {formato -> escritor}. Por convenção `formato` == extensão do
arquivo. Adicionar PDF/outro formato = escrever a função e registrá-la aqui — o
núcleo (core.exportar) e a tool não mudam.
"""
import csv
import re
from decimal import Decimal
from typing import Any, Callable, Dict, List

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE


# ── XLSX ─────────────────────────────────────────────────────────────────────

def _celula_xlsx(v: Any) -> Any:
    """Converte tipos que o openpyxl não serializa nativamente (Decimal, bytes,
    e strings com caracteres de controle que o Excel recusa)."""
    if v is None or isinstance(v, (int, float, bool)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, str):
        return ILLEGAL_CHARACTERS_RE.sub("", v)
    return v  # datetime/date passam direto


def escrever_xlsx(linhas: List[Dict[str, Any]], colunas: List[str],
                  caminho: str, titulo: str = "") -> None:
    # write_only: escrita em streaming, baixo uso de memória p/ resultados grandes.
    wb = Workbook(write_only=True)
    # nome de aba do Excel: máx 31 chars, sem os caracteres []:*?/\
    nome_aba = re.sub(r"[\[\]:*?/\\]", " ", titulo).strip()[:31] or "Dados"
    ws = wb.create_sheet(title=nome_aba)
    ws.append([str(c) for c in colunas])
    for linha in linhas:
        ws.append([_celula_xlsx(linha.get(c)) for c in colunas])
    wb.save(caminho)


# ── CSV ──────────────────────────────────────────────────────────────────────

def _celula_csv(v: Any) -> Any:
    """Formata valores p/ CSV pt-BR (Excel): decimal com vírgula, par com o
    delimitador ';' (por isso a vírgula no número não conflita com o separador)."""
    if v is None:
        return ""
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float):
        return repr(v).replace(".", ",")
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    return v


def escrever_csv(linhas: List[Dict[str, Any]], colunas: List[str],
                 caminho: str, titulo: str = "") -> None:
    # utf-8-sig (BOM) + delimitador ';' → abre direto no Excel pt-BR com acentos.
    with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(colunas)
        for linha in linhas:
            writer.writerow([_celula_csv(linha.get(c)) for c in colunas])


FORMATOS: Dict[str, Callable[..., None]] = {
    "xlsx": escrever_xlsx,
    "csv": escrever_csv,
}
