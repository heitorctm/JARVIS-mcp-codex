#!/usr/bin/env python3
"""Geometria dos gráficos dos relatórios HTML — SEM markup (compartilhado).

Cada função devolve um dict de GEOMETRIA (posições, tamanhos, cores, rótulos e
tooltips já formatados) que a macro `desenhar()` de `templates/_graficos.html.j2`
transforma em SVG. Ordem de desenho fixa da macro: grades → retângulos →
caminhos → pontos → textos. Nenhuma tag HTML/SVG é montada aqui.

Usado pelos módulos de dados de todos os relatórios (contas_a_receber,
contas_a_pagar, ...) — o que for específico de UM relatório (cores de faixa,
categorias) vive no `dados.py` dele e entra aqui por parâmetro.

Convenções:
- classes de texto: cLbl (rótulo), cVal (valor), cMut (apoio) — definidas no CSS;
- `cor` é um literal CSS (hex ou var(--...)) aplicado em fill/stroke;
- funções devolvem None quando não há dados (o template pula o gráfico).
"""
from typing import Any, Callable, Dict, List, Optional, Tuple

from relatorios.render import moeda, num

Geometria = Dict[str, Any]
Item = Tuple[str, float, str]  # (rotulo, valor, tooltip)

# 'moeda_int' = R$ sem centavos, para rótulo de gráfico com muitas colunas
# (o valor cheio segue no tooltip) — evita rótulos vizinhos se sobreporem.
_FMT: Dict[str, Callable[[Any], str]] = {
    "moeda": moeda,
    "num": num,
    "moeda_int": lambda v: "R$ " + num(round(float(v or 0))),
}


def _novo(largura: float, altura: float, rolagem: bool = False) -> Geometria:
    return {
        "largura": largura, "altura": altura, "rolagem": rolagem,
        "grades": [], "retangulos": [], "caminhos": [], "pontos": [], "textos": [],
    }


def _txt(g: Geometria, x: float, y: float, texto: str,
         classe: str = "cLbl", anchor: str = "start") -> None:
    g["textos"].append({"x": round(x, 1), "y": round(y, 1),
                        "texto": texto, "classe": classe, "anchor": anchor})


def _rect(g: Geometria, x: float, y: float, w: float, h: float,
          cor: str, tooltip: str, borda: bool = False) -> None:
    g["retangulos"].append({"x": round(x, 1), "y": round(y, 1),
                            "w": round(w, 1), "h": round(h, 1),
                            "cor": cor, "tooltip": tooltip, "borda": borda})


def _grade(g: Geometria, x1: float, y1: float, x2: float, y2: float,
           classe: str = "grade") -> None:
    g["grades"].append({"x1": round(x1, 1), "y1": round(y1, 1),
                        "x2": round(x2, 1), "y2": round(y2, 1), "classe": classe})


def _passo_grade(vmax: float) -> float:
    """Menor passo 'redondo' que gera ate ~5 linhas de grade."""
    candidatos = [100.0, 250.0, 500.0, 1e3, 2.5e3, 5e3, 1e4, 2.5e4, 5e4,
                  1e5, 2.5e5, 5e5, 1e6, 2.5e6, 5e6, 1e7, 2.5e7, 5e7]
    for p in candidatos:
        if vmax / p <= 5:
            return p
    return candidatos[-1]


def _rotulo_grade(v: float) -> str:
    if v == 0:
        return "0"
    if v >= 1e6:
        return f"{v / 1e6:.1f}".replace(".", ",").replace(",0", "") + " mi"
    if v >= 1e3:
        return f"{v / 1e3:.0f} mil"
    return f"{v:.0f}"


def barras_h(itens: List[Item], largura: float = 520,
             cores: Optional[List[str]] = None, fmt: str = "moeda") -> Optional[Geometria]:
    """Barras horizontais de magnitude. itens = [(rotulo, valor, tooltip)]."""
    if not itens:
        return None
    formato = _FMT[fmt]
    alt_barra, gap, pad_top, esq = 26, 14, 8, 4
    rot_larg = max(len(i[0]) for i in itens) * 6.8 + 14
    area = largura - rot_larg - 124
    vmax = max((i[1] for i in itens), default=1) or 1
    g = _novo(largura, pad_top + len(itens) * (alt_barra + gap))
    for k, (rotulo, valor, tooltip) in enumerate(itens):
        y = pad_top + k * (alt_barra + gap)
        _txt(g, esq + rot_larg - 8, y + alt_barra * 0.70, rotulo, "cLbl", "end")
        if valor > 0:
            w = max(area * valor / vmax, 2.0)
            cor = cores[k] if cores else "var(--accent)"
            _rect(g, esq + rot_larg, y, w, alt_barra, cor,
                  tooltip or formato(valor), borda=True)
        else:
            w = 0
            _grade(g, esq + rot_larg, y + alt_barra / 2,
                   esq + rot_larg + 6, y + alt_barra / 2, "eixo")
        _txt(g, esq + rot_larg + w + 8, y + alt_barra * 0.70, formato(valor), "cVal")
    return g


def colunas(itens: List[Item], largura: float = 460, altura: float = 210,
            cor: str = "var(--accent)", fmt: str = "moeda") -> Optional[Geometria]:
    """Colunas verticais de 1 série. itens = [(rotulo, valor, extra_do_rotulo)]."""
    if not itens:
        return None
    formato = _FMT[fmt]
    pad_esq, pad_dir, pad_top, pad_baixo = 10, 10, 28, 28
    area_w = largura - pad_esq - pad_dir
    area_h = altura - pad_top - pad_baixo
    vmax = max((i[1] for i in itens), default=1) or 1
    banda = area_w / len(itens)
    lw = min(52.0, banda * 0.55)
    y0 = pad_top + area_h
    g = _novo(largura, altura)
    _grade(g, pad_esq, y0, largura - pad_dir, y0, "eixo")
    for k, (rotulo, valor, extra) in enumerate(itens):
        h = area_h * valor / vmax
        x = pad_esq + banda * k + (banda - lw) / 2
        y = y0 - h
        tooltip = f"{rotulo}: {moeda(valor)}" + (f" ({extra})" if extra else "")
        _rect(g, x, y, lw, max(h, 2.0), cor, tooltip)
        _txt(g, x + lw / 2, y - 7, formato(valor), "cVal", "middle")
        # rótulo do eixo X = só o mês/categoria; o `extra` (qtd) fica no tooltip,
        # evitando colisão quando há muitas colunas
        _txt(g, x + lw / 2, y0 + 17, rotulo, "cLbl", "middle")
    return g


def divergentes(itens: List[Tuple[str, float]], largura: float = 560,
                rotulo_neg: str = "pagou adiantado",
                rotulo_pos: str = "pagou com atraso",
                fmt: str = "dias") -> Optional[Geometria]:
    """Barras horizontais divergentes em torno de zero (dias de atraso médio,
    ou valores R$ com `fmt='moeda'` — ex.: créditos vs abatimentos de comissão).

    Zonas reservadas — [rotulo][zona de valor][barra esq][centro][barra dir]
    [zona de valor] — para rótulo nunca colidir nem vazar. Negativo (pagou
    adiantado) = var(--ok); positivo = var(--crit). Os rótulos das zonas são
    parametrizáveis (ex.: "pagamos adiantado" no relatório de contas a pagar).
    Em `fmt='moeda'` a leitura de cor INVERTE (positivo = entrada = var(--ok))
    e o rótulo acompanha o tamanho do maior texto.
    """
    if not itens:
        return None
    alt_barra, gap, pad_top = 26, 13, 8
    if fmt == "moeda":
        # rótulos longos (tipos de evento) + valores R$ maiores que "±x,x dias"
        rot_larg = max(50.0, max(len(i[0]) for i in itens) * 6.8 + 14)
        zona_lbl = 110
    else:
        rot_larg, zona_lbl = 50, 92
    meia = (largura - rot_larg - 2 * zona_lbl - 12) / 2
    centro = rot_larg + zona_lbl + meia
    vabs = max(abs(v) for _, v in itens) or 1
    y_fim = pad_top + len(itens) * (alt_barra + gap) - gap + 8
    g = _novo(largura, pad_top + len(itens) * (alt_barra + gap) + 20)
    _grade(g, centro, pad_top - 4, centro, y_fim, "eixo")
    for k, (rotulo, valor) in enumerate(itens):
        y = pad_top + k * (alt_barra + gap)
        w = meia * abs(valor) / vabs
        if fmt == "moeda":
            cor = "var(--crit)" if valor < 0 else "var(--ok)"
            rotulo_valor = moeda(valor)
        else:
            cor = "var(--ok)" if valor <= 0 else "var(--crit)"
            rotulo_valor = f"{valor:+.1f}".replace(".", ",") + " dias"
        x = centro - w if valor <= 0 else centro
        _txt(g, rot_larg - 8, y + alt_barra * 0.70, rotulo, "cLbl", "end")
        _rect(g, x, y, max(w, 2.0), alt_barra, cor, f"{rotulo}: {rotulo_valor}")
        tx = centro - w - 8 if valor <= 0 else centro + w + 8
        _txt(g, tx, y + alt_barra * 0.70, rotulo_valor, "cVal",
             "end" if valor <= 0 else "start")
    _txt(g, centro - 6, y_fim + 15, rotulo_neg, "cMut", "end")
    _txt(g, centro + 6, y_fim + 15, rotulo_pos, "cMut", "start")
    return g


def linhas_temporais(meses: List[str], series: List[Tuple[str, str, Dict[str, float]]],
                     largura: float = 980, altura: float = 300) -> Optional[Geometria]:
    """Linhas multi-série por mês. series = [(nome, cor, {mes: valor})]."""
    if not meses or not series:
        return None
    pad_esq, pad_dir, pad_top, pad_baixo = 64, 16, 14, 34
    area_w = largura - pad_esq - pad_dir
    area_h = altura - pad_top - pad_baixo
    vmax_dados = max((max(d.values()) if d else 0.0) for _, _, d in series) or 1
    passo = _passo_grade(vmax_dados)
    vmax = (int(vmax_dados // passo) + 1) * passo
    n = len(meses)

    def x_de(i: int) -> float:
        return pad_esq + (area_w * i / (n - 1) if n > 1 else area_w / 2)

    def y_de(v: float) -> float:
        return pad_top + area_h * (1 - v / vmax)

    g = _novo(largura, altura, rolagem=True)
    v = 0.0
    while v <= vmax:
        y = y_de(v)
        _grade(g, pad_esq, y, largura - pad_dir, y)
        _txt(g, pad_esq - 8, y + 3.5, _rotulo_grade(v), "cMut", "end")
        v += passo
    from relatorios.render import mes_br
    for i, m in enumerate(meses):
        if i % 3 == 0 or i == n - 1:
            _txt(g, x_de(i), altura - pad_baixo + 16, mes_br(m), "cMut", "middle")
    for nome, cor, dados in series:
        pontos = [(x_de(i), y_de(dados.get(m, 0.0))) for i, m in enumerate(meses)]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pontos)
        g["caminhos"].append({"d": d, "cor": cor})
        for i, (x, y) in enumerate(pontos):
            g["pontos"].append({
                "cx": round(x, 1), "cy": round(y, 1), "cor": cor,
                "tooltip": f"{nome} - {mes_br(meses[i])}: {moeda(dados.get(meses[i], 0.0))}",
            })
    return g


def empilhadas(grupos: List[Any], categorias: List[Tuple[str, str]],
               dados: Dict[Tuple[Any, str], float],
               largura: float = 560, altura: float = 260,
               mostrar_total: bool = True, rotulo_pct: bool = False,
               rolagem: bool = False, fmt: str = "moeda") -> Optional[Geometria]:
    """Colunas empilhadas. grupos = eixo X (ex.: anos); categorias = [(nome, cor)];
    dados[(grupo, categoria)] = valor. Teto do eixo = próximo múltiplo do passo
    acima do maior total (a barra mais alta fica sempre abaixo da última grade).

    `mostrar_total=False` omite o valor R$ no topo da barra; `rotulo_pct=True`
    escreve a participação de cada faixa DENTRO dela (só onde couber) — modo
    "noção de grandeza + composição", sem poluir de números; `fmt='moeda_int'`
    põe o total no topo sem centavos (rótulos vizinhos não se sobrepõem com
    muitas colunas). `rolagem=True` para muitas colunas (scroll no template).
    """
    if not grupos or not dados:
        return None
    pad_esq, pad_dir, pad_top, pad_baixo = 70, 12, 12, 30
    area_w = largura - pad_esq - pad_dir
    area_h = altura - pad_top - pad_baixo
    totais = {a: sum(dados.get((a, c), 0.0) for c, _ in categorias) for a in grupos}
    maior = max(totais.values()) or 1
    passo = _passo_grade(maior)
    vmax = (int(maior // passo) + 1) * passo
    banda = area_w / len(grupos)
    lw = min(72.0, banda * 0.5)
    y0 = pad_top + area_h
    g = _novo(largura, altura, rolagem=rolagem)
    v = 0.0
    while v <= vmax:
        y = pad_top + area_h * (1 - v / vmax)
        _grade(g, pad_esq, y, largura - pad_dir, y)
        _txt(g, pad_esq - 8, y + 3.5, _rotulo_grade(v), "cMut", "end")
        v += passo
    for k, grupo in enumerate(grupos):
        x = pad_esq + banda * k + (banda - lw) / 2
        y_acc = y0
        total_grupo = totais[grupo]
        for cat, cor in categorias:
            valor = dados.get((grupo, cat), 0.0)
            if valor <= 0:
                continue
            h = area_h * valor / vmax
            y_acc -= h
            pct = 100.0 * valor / total_grupo if total_grupo else 0.0
            _rect(g, x, y_acc, lw, max(h, 1.2), cor,
                  f"{grupo} - {cat}: {moeda(valor)}"
                  + (f" ({pct:.0f}%)" if rotulo_pct else ""), borda=True)
            # % dentro da faixa — só quando a faixa é alta o bastante para o
            # texto não vazar por cima da vizinha (o tooltip sempre tem o valor)
            if rotulo_pct and h >= 15:
                _txt(g, x + lw / 2, y_acc + h / 2 + 4,
                     f"{pct:.0f}%", "cPct", "middle")
        _txt(g, x + lw / 2, y0 + 18, str(grupo), "cLbl", "middle")
        if mostrar_total:
            _txt(g, x + lw / 2, y_acc - 7, _FMT[fmt](total_grupo), "cVal", "middle")
    return g
