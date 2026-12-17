#!/usr/bin/env python3
"""Motor de renderização dos relatórios HTML (Jinja2) — agnóstico de relatório.

Único ponto que toca o Jinja2. Os templates vivem em `relatorios/templates/`;
os filtros pt-BR registrados aqui são a formatação canônica dos relatórios
(moeda, número, percentual, datas). Editar um relatório = editar o template;
este módulo não muda quando entra um relatório novo.

O import do Jinja2 é LAZY (dentro de `_ambiente()`): o boot do servidor MCP não
depende da lib — só a primeira renderização exige `pip install jinja2`.
"""
import os
from datetime import date, datetime
from functools import lru_cache
from typing import Any, Dict

_TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")

_MESES_CURTO = ["jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez"]


# ── Filtros de formatação pt-BR ───────────────────────────────────────────────
def moeda(v: Any, com_rs: bool = True) -> str:
    """1234.5 -> 'R$ 1.234,50' (negativo vira prefixo '-'). None/'' -> '—'."""
    if v is None or v == "":
        return "—"
    v = float(v)
    neg = v < 0
    s = f"{abs(v):,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")
    return ("-" if neg else "") + ("R$ " if com_rs else "") + s


def num(v: Any) -> str:
    """1234 -> '1.234'. None -> '—'."""
    if v is None or v == "":
        return "—"
    return f"{float(v):,.0f}".replace(",", ".")


def pct(v: Any, dec: int = 1) -> str:
    """12.34 -> '12,3%'. None -> '—'."""
    if v is None or v == "":
        return "—"
    return f"{float(v):.{dec}f}".replace(".", ",") + "%"


def dias_rel(v: Any) -> str:
    """Atraso médio com sinal: -14.09 -> '-14,1 dias'; 4.57 -> '+4,6 dias'."""
    if v is None:
        return "—"
    return f"{float(v):+.1f}".replace(".", ",") + " dias"


def _como_data(v: Any):
    """Aceita date/datetime/'YYYY-MM-DD' e devolve date (ou None)."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()


def data_br(v: Any) -> str:
    """date/'2026-07-28' -> '28/07/2026'. None -> '—'."""
    d = _como_data(v)
    return d.strftime("%d/%m/%Y") if d else "—"


def data_curta(v: Any) -> str:
    """date/'2026-07-28' -> '28/07/26'. None -> '—'."""
    d = _como_data(v)
    return d.strftime("%d/%m/%y") if d else "—"


def mes_br(ym: Any) -> str:
    """'2026-07' -> 'jul/26'."""
    if not ym:
        return "—"
    a, m = str(ym)[:7].split("-")
    return f"{_MESES_CURTO[int(m) - 1]}/{a[2:]}"


FILTROS = {
    "moeda": moeda,
    "num": num,
    "pct": pct,
    "dias_rel": dias_rel,
    "data_br": data_br,
    "data_curta": data_curta,
    "mes_br": mes_br,
}


@lru_cache(maxsize=1)
def _ambiente():
    """Environment Jinja2 cacheado (FileSystemLoader em templates/, autoescape HTML)."""
    from jinja2 import Environment, FileSystemLoader, select_autoescape  # lazy

    env = Environment(
        loader=FileSystemLoader(_TEMPLATES_DIR),
        autoescape=select_autoescape(
            enabled_extensions=("html", "htm", "j2"), default_for_string=True
        ),
        trim_blocks=True,
        lstrip_blocks=True,
        # rede de segurança: um campo NULL do banco vira '—' em vez do literal 'None'
        # (os filtros moeda/data_* já tratam None; isto cobre os campos crus restantes)
        finalize=lambda v: "—" if v is None else v,
    )
    env.filters.update(FILTROS)
    return env


def renderizar(template: str, contexto: Dict[str, Any]) -> str:
    """Renderiza `templates/<template>` com o contexto e devolve o HTML completo."""
    return _ambiente().get_template(template).render(**contexto)
