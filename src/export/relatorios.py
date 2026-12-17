#!/usr/bin/env python3
"""Estilo POR RELATÓRIO para a exportação em PDF — ponto de extensão.

O motor `export/pdf.py` é agnóstico de relatório. Cada relatório formatado declara aqui
o que é dele e injeta no motor via `exportar_markdown_pdf(..., css_extra=, substituicoes=)`:
- `<X>_SUBSTITUICOES` — mapa str→str aplicado ao Markdown antes do parse (ex.: trocar o
  faról emoji por um marcador colorido);
- `<X>_CSS` — CSS adicional (ex.: as cores das classes de faról).

Adicionar um relatório novo = declarar suas constantes aqui + chamar o motor na tool.
O `RELATORIOS` (dict nome→renderizador) segue reservado p/ relatórios totalmente
self-contained no futuro; hoje os consumidores chamam o motor direto com seu estilo.
"""
from typing import Callable, Dict

# ── Estoque (1º consumidor) ──────────────────────────────────────────────────
# Faról → marcador "●" colorido (mantém o rótulo de texto ao lado). Sobrescreve o
# default do motor (que removeria esses emojis).
ESTOQUE_SUBSTITUICOES: Dict[str, str] = {
    "🔴": '<span class="farol farol-critico">●</span>',
    "🟡": '<span class="farol farol-pedir">●</span>',
    "🔵": '<span class="farol farol-controlado">●</span>',
    "⚫": '<span class="farol farol-sobre">●</span>',
    "⚪": '<span class="farol farol-semgiro">●</span>',
}

ESTOQUE_CSS = """
.farol { font-size: 1.05em; line-height: 1; }
.farol-critico { color: #e74c3c; }
.farol-pedir { color: #d4ac0d; }
.farol-controlado { color: #2e86c1; }
.farol-sobre { color: #566573; }
.farol-semgiro { color: #aeb6bf; }
"""


RELATORIOS: Dict[str, Callable[..., str]] = {}
