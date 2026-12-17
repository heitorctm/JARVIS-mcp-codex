#!/usr/bin/env python3
"""Motor GENÉRICO Markdown → HTML → PDF (WeasyPrint). Agnóstico de relatório.

Qualquer tool que devolva Markdown pode virar PDF: chame
`export.core.exportar_markdown_pdf(md, ...)`, que usa `markdown_para_pdf` aqui. Cada
relatório injeta só o que é dele:
- `css_extra`     — CSS adicional do relatório (ex.: cores do faról do estoque);
- `substituicoes` — mapa str→str aplicado ao MD antes do parse (ex.: faról emoji → badge colorido).
O motor (este arquivo) não muda quando entra um relatório novo.

WeasyPrint é importado de forma LAZY (dentro da função): as libs de sistema (cairo/pango)
só são exigidas ao gerar PDF — o boot do servidor e as chamadas normais não dependem delas.
"""
import base64
import datetime as _dt
import os
from typing import Dict, Optional

import markdown as _md

# Emojis que o PDF não renderiza bem → removidos por padrão (os rótulos de texto ao lado
# preservam o sentido). Um relatório pode sobrescrever entradas via `substituicoes`
# (ex.: o estoque troca o faról por um marcador colorido em vez de remover).
_EMOJI_PADRAO: Dict[str, str] = {
    e: "" for e in ("📦", "⚠️", "🟥", "🟦", "🟫", "🔴", "🟡", "🔵", "⚫", "⚪", "📄", "✅")
}

_CSS_BASE = """
@page {
  size: A4 landscape; margin: 1.2cm;
  @bottom-right { content: "Página " counter(page) " de " counter(pages); font-size: 7pt; color: #888; }
}
body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 8pt; color: #222; }
h1 { font-size: 15pt; color: #c0392b; margin: 0 0 2px 0; }
h2 { font-size: 12pt; color: #1a5276; margin: 0 0 4px 0; page-break-before: always; }
h2:first-of-type { page-break-before: avoid; }
h3 { font-size: 10pt; color: #333; margin: 8px 0 2px 0; }
p, li { margin: 2px 0; }
table { width: 100%; border-collapse: collapse; font-size: 7.2pt; margin: 4px 0; }
th, td { border: 0.5pt solid #ccc; padding: 2px 4px; text-align: left; }
th { background: #eef2f7; }
thead { display: table-header-group; }
blockquote { border-left: 2pt solid #888; margin: 4px 0; padding: 2px 8px; background: #f7f7f7; }
.cabecalho { color: #555; font-size: 8pt; margin-bottom: 6px; }
.cabecalho .titulo { font-size: 13pt; color: #c0392b; font-weight: bold; }
"""


# ── Logo da empresa (canto superior-esquerdo de toda página) ─────────────────
_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
_LOGO_MIME = {
    ".svg": "image/svg+xml", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
}


def _achar_logo() -> str:
    """Caminho do logo: `EXPORT_PDF_LOGO_PATH` (override) ou o 1º arquivo em export/assets/."""
    caminho = os.getenv("EXPORT_PDF_LOGO_PATH")
    if caminho:
        return caminho
    if not os.path.isdir(_ASSETS_DIR):
        return ""
    for nome in sorted(os.listdir(_ASSETS_DIR)):
        if os.path.splitext(nome)[1].lower() in _LOGO_MIME:
            return os.path.join(_ASSETS_DIR, nome)
    return ""


def _logo_data_uri() -> str:
    """Logo como data URI p/ embutir no PDF (self-contained). '' se não houver → PDF sem logo."""
    caminho = _achar_logo()
    if not caminho or not os.path.isfile(caminho):
        return ""
    mime = _LOGO_MIME.get(os.path.splitext(caminho)[1].lower(), "image/png")
    with open(caminho, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def markdown_para_pdf(md: str, titulo: str = "", caminho: str = "",
                      css_extra: str = "", substituicoes: Optional[Dict[str, str]] = None) -> None:
    """Renderiza o Markdown `md` num PDF gravado em `caminho` (WeasyPrint).

    `titulo` vira um cabeçalho textual (+ data de geração). `css_extra` e `substituicoes`
    permitem que cada relatório injete seu estilo/símbolos sem alterar o motor.
    """
    subs = {**_EMOJI_PADRAO, **(substituicoes or {})}
    texto = md
    for de, para in subs.items():
        texto = texto.replace(de, para)

    corpo = _md.markdown(texto, extensions=["tables", "sane_lists"])
    gerado = _dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    cabecalho = (
        f'<div class="cabecalho"><span class="titulo">{titulo}</span><br>Gerado em {gerado}</div>'
        if titulo else ""
    )

    # Logo no canto superior-esquerdo de TODA página: elemento "running" no margin box
    # @top-left do @page (o WeasyPrint repete em cada página e reserva espaço, sem sobrepor
    # o conteúdo). Sem arquivo de logo, nada é adicionado.
    logo_uri = _logo_data_uri()
    if logo_uri:
        logo_css = (
            "@page { margin-top: 1.7cm; @top-left { content: element(logoFast); vertical-align: middle; } }\n"
            ".logo-fast { position: running(logoFast); }\n"
            ".logo-fast img { height: 1cm; width: auto; }\n"
        )
        logo_div = f'<div class="logo-fast"><img src="{logo_uri}"></div>'
    else:
        logo_css = ""
        logo_div = ""

    html = (
        f"<html><head><meta charset='utf-8'><style>{_CSS_BASE}{logo_css}{css_extra}</style></head>"
        f"<body>{logo_div}{cabecalho}{corpo}</body></html>"
    )

    from weasyprint import HTML  # lazy: libs de sistema (cairo/pango) só p/ esta função
    HTML(string=html).write_pdf(caminho)
