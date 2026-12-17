"""Exportação de arquivos locais com o mesmo retorno da variante DEV."""
import os
import re
import shutil
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional

from config import RAIZ_PROJETO

from .formatos import FORMATOS


def nome_arquivo_seguro(base: str, titulo: str, formato: str) -> str:
    """Monta o nome do arquivo com data, hora e extensão."""
    bruto = base or titulo or "consulta"
    bruto = re.sub(r"\.(xlsx|csv|pdf)$", "", bruto, flags=re.IGNORECASE)
    seguro = re.sub(r"[^\w\-]+", "_", bruto, flags=re.UNICODE).strip("_") or "consulta"
    return f"{seguro}_{datetime.now():%Y%m%d_%H%M%S}.{formato}"


def publicar(caminho_local: str, nome_destino: str) -> Dict[str, Any]:
    """Copia para a raiz local e mantém os campos esperados pelas ferramentas."""
    destino = os.path.join(RAIZ_PROJETO, nome_destino)
    shutil.copyfile(caminho_local, destino)
    return {"url": destino, "nome_arquivo": nome_destino, "caminho_local": destino}


def exportar(linhas: List[Dict[str, Any]], formato: str, nome_arquivo: str,
             titulo: str = "") -> Dict[str, Any]:
    """Gera um arquivo TABULAR (xlsx/csv) a partir de `linhas` e salva localmente.

    Retorna {url, nome_arquivo, total_linhas, colunas}. O arquivo temporário é sempre
    removido ao fim. A cópia final é delegada a `publicar`.
    """
    if formato not in FORMATOS:
        raise ValueError(f"Formato '{formato}' não suportado. Use um de: {sorted(FORMATOS)}")
    if not linhas:
        raise ValueError("Consulta sem resultados — nenhum arquivo gerado.")

    colunas = list(linhas[0].keys())
    escritor = FORMATOS[formato]

    fd, caminho = tempfile.mkstemp(suffix=f".{formato}", prefix="export_")
    os.close(fd)
    try:
        escritor(linhas, colunas, caminho, titulo)
        res = publicar(caminho, nome_arquivo)
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass

    res["total_linhas"] = len(linhas)
    res["colunas"] = colunas
    return res


def exportar_markdown_pdf(md: str, titulo: str, nome_arquivo: str,
                          css_extra: str = "",
                          substituicoes: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Renderiza Markdown → PDF (motor genérico) e salva localmente.

    AGNÓSTICO de relatório: qualquer tool que devolva Markdown pode usar. Cada relatório
    injeta seu estilo via `css_extra`/`substituicoes` (ver export/relatorios.py). Retorna
    {url, nome_arquivo}. O import do motor (e do WeasyPrint) é lazy.
    """
    if not md or not md.strip():
        raise ValueError("Markdown vazio — nenhum PDF gerado.")

    from .pdf import markdown_para_pdf  # lazy: WeasyPrint só é importado aqui

    fd, caminho = tempfile.mkstemp(suffix=".pdf", prefix="export_")
    os.close(fd)
    try:
        markdown_para_pdf(md, titulo, caminho, css_extra=css_extra, substituicoes=substituicoes)
        res = publicar(caminho, nome_arquivo)
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass
    return res
