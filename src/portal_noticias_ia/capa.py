"""Etapa 3 — capas próprias geradas com Pillow (nenhuma imagem de terceiros é copiada).

As capas são tipográficas, no espírito de um card editorial de jornal: papel claro, nome do
jornal no alto com fio duplo, um bloco de cor sólida (a cor da editoria, escurecida até ficar
sóbria e legível), chapéu em versalete, manchete em serifa e crédito pequeno. Sem degradês,
sem sombras, sem ícones.

Para cada matéria são gerados:

* ``social.png`` / ``social.jpg`` — 1080x1350 (retrato 4:5, ideal para Instagram/Facebook);
* ``og.png`` — 1200x630 (Open Graph / Twitter Card);
* ``capa.webp`` e ``mini.webp`` — versões leves (bloco de cor sangrado) para o site.

As fontes (Source Serif 4 e Libre Franklin, licença OFL) vêm junto do pacote, então a arte sai
igual em qualquer sistema. ``[site].fonte_ttf`` troca a fonte da manchete.
"""

from __future__ import annotations

import colorsys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TAMANHO_SOCIAL = (1080, 1350)
TAMANHO_OG = (1200, 630)
TAMANHO_MINI = (640, 336)

PAPEL = (247, 245, 240)
TINTA = (18, 18, 18)
CINZA = (96, 92, 86)

_DIR_FONTES = Path(__file__).resolve().parent / "fontes"
_FONTES_PACOTE = {
    "titulo": "SourceSerif4-Display-Bold.ttf",
    "marca": "SourceSerif4-Display-Black.ttf",
    "sans": "LibreFranklin-Regular.ttf",
    "sans_forte": "LibreFranklin-SemiBold.ttf",
}
# Reservas do sistema, caso a pasta de fontes do pacote tenha sido removida.
_RESERVA_SERIFA = [
    "DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "C:/Windows/Fonts/georgiab.ttf",
]
_RESERVA_SANS = [
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
]

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]

_cache_fontes: dict[tuple[str, int, str], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def carregar_fonte(tamanho: int, negrito: bool = True, preferida: str = "", estilo: str = ""):
    """Fonte para as capas.

    ``estilo``: ``titulo`` (serifa da manchete), ``marca`` (serifa pesada do nome do jornal),
    ``sans`` ou ``sans_forte``. Sem estilo, ``negrito`` escolhe entre ``titulo`` e ``sans``.
    ``preferida`` (``[site].fonte_ttf``) só substitui a fonte da manchete.
    """
    estilo = estilo or ("titulo" if negrito else "sans")
    chave = (estilo, tamanho, preferida)
    if chave in _cache_fontes:
        return _cache_fontes[chave]
    candidatas: list[str] = []
    if preferida and estilo == "titulo":
        candidatas.append(preferida)
    candidatas.append(str(_DIR_FONTES / _FONTES_PACOTE.get(estilo, _FONTES_PACOTE["titulo"])))
    candidatas += _RESERVA_SERIFA if estilo in ("titulo", "marca") else _RESERVA_SANS
    fonte = None
    for c in candidatas:
        try:
            fonte = ImageFont.truetype(c, tamanho)
            break
        except OSError:
            continue
    if fonte is None:
        try:
            fonte = ImageFont.load_default(size=tamanho)
        except TypeError:  # pragma: no cover - Pillow antigo
            fonte = ImageFont.load_default()
    _cache_fontes[chave] = fonte
    return fonte


# ---- cor -------------------------------------------------------------------
def _rgb(cor: str) -> tuple[int, int, int]:
    cor = cor.lstrip("#")
    if len(cor) == 3:
        cor = "".join(c * 2 for c in cor)
    try:
        return int(cor[0:2], 16), int(cor[2:4], 16), int(cor[4:6], 16)
    except ValueError:
        return 31, 59, 90


def _misturar(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _luminancia(c: tuple[int, int, int]) -> float:
    def canal(v: int) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (canal(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def cor_sobria(cor: str) -> tuple[int, int, int]:
    """Deixa a cor da editoria sóbria: tira o excesso de saturação e escurece até o texto em papel
    ficar confortável de ler (contraste >= 7, nível AAA)."""
    r, g, b = _rgb(cor)
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    s = min(s, 0.5)
    rgb = tuple(round(x * 255) for x in colorsys.hsv_to_rgb(h, s, v))
    for _ in range(40):
        if contraste(rgb, PAPEL) >= 7.5:  # type: ignore[arg-type]
            break
        rgb = _misturar(rgb, TINTA, 0.08)  # type: ignore[arg-type]
    return rgb  # type: ignore[return-value]


# ---- texto -----------------------------------------------------------------
def quebrar_linhas(texto: str, fonte, largura_max: float) -> list[str]:
    linhas: list[str] = []
    atual = ""
    for palavra in texto.split():
        teste = f"{atual} {palavra}".strip()
        if fonte.getlength(teste) <= largura_max or not atual:
            atual = teste
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas


def _ajustar_titulo(texto: str, largura: float, altura: float, maximo: int, minimo: int, max_linhas: int, preferida: str):
    tamanho = maximo
    while True:
        fonte = carregar_fonte(tamanho, True, preferida, "titulo")
        linhas = quebrar_linhas(texto, fonte, largura)
        entrelinha = int(tamanho * 1.08)
        if (len(linhas) <= max_linhas and len(linhas) * entrelinha <= altura) or tamanho <= minimo:
            if len(linhas) > max_linhas:
                linhas = linhas[:max_linhas]
                linhas[-1] = linhas[-1].rstrip(".,;:") + "…"
            elif len(linhas) > 1:
                linhas = _equilibrar(texto, fonte, largura, len(linhas))
            return fonte, linhas, entrelinha
        tamanho -= 2


def _equilibrar(texto: str, fonte, largura: float, n: int) -> list[str]:
    """Como o ``text-wrap: balance`` do CSS: a menor largura que mantém o mesmo número de linhas,
    para não sobrar uma palavra sozinha na última linha da manchete."""
    baixo, alto = largura * 0.45, largura
    for _ in range(14):
        meio = (baixo + alto) / 2
        if len(quebrar_linhas(texto, fonte, meio)) <= n:
            alto = meio
        else:
            baixo = meio
    return quebrar_linhas(texto, fonte, alto)


def _versalete(d: ImageDraw.ImageDraw, xy: tuple[float, float], texto: str, fonte, cor, espaco: float) -> float:
    """Escreve em caixa-alta com espaçamento entre letras (chapéu de jornal). Devolve a largura."""
    x, y = xy
    inicio = x
    for ch in texto.upper():
        d.text((x, y), ch, font=fonte, fill=cor)
        x += fonte.getlength(ch) + espaco
    return x - inicio - espaco


def _largura_versalete(texto: str, fonte, espaco: float) -> float:
    return sum(fonte.getlength(ch) for ch in texto.upper()) + espaco * max(0, len(texto) - 1)


def _data_extenso(data: datetime) -> str:
    return f"{data.day} de {MESES[data.month - 1]} de {data.year}"


def _cabecalho(d: ImageDraw.ImageDraw, w: int, margem: int, topo: int, escala: float, site: str,
               data: datetime | None, dominio: str = "") -> int:
    """Nome do jornal, data à direita e fio duplo. Devolve o y logo abaixo do fio."""
    f_marca = carregar_fonte(round(46 * escala), estilo="marca")
    l, t, r, b = d.textbbox((0, 0), site, font=f_marca)
    d.text((margem - l, topo - t), site, font=f_marca, fill=TINTA)
    base = topo + (b - t)
    f_data = carregar_fonte(round(21 * escala), estilo="sans")
    direita = _data_extenso(data) if data is not None else dominio
    if direita:
        _, t2, r2, b2 = d.textbbox((0, 0), direita, font=f_data)
        d.text((w - margem - r2, base - b2), direita, font=f_data, fill=CINZA)
    y = base + round(20 * escala)
    d.rectangle([margem, y, w - margem, y + max(2, round(3 * escala)) - 1], fill=TINTA)
    y += max(2, round(3 * escala)) + max(2, round(4 * escala))
    d.rectangle([margem, y, w - margem, y], fill=TINTA)
    return y + 1


def _bloco(d: ImageDraw.ImageDraw, caixa: tuple[int, int, int, int], titulo: str, categoria: str, cor,
           escala: float, retrato: bool, fonte_preferida: str, canto_direito: str = "") -> None:
    """Bloco de cor sólida com chapéu, fio fino e manchete em serifa (ancorada embaixo)."""
    x0, y0, x1, y1 = caixa
    d.rectangle(caixa, fill=cor)
    pad = round((60 if retrato else 44) * escala)
    texto_cor = PAPEL
    apagado = _misturar(cor, PAPEL, 0.62)
    f_cat = carregar_fonte(round((25 if retrato else 19) * escala), estilo="sans_forte")
    esp = 0.16 * f_cat.size
    _, t, _, b = d.textbbox((0, 0), "A", font=f_cat)
    y_cat = y0 + pad
    _versalete(d, (x0 + pad, y_cat - t), categoria, f_cat, texto_cor, esp)
    if canto_direito:
        f_dir = carregar_fonte(round((21 if retrato else 17) * escala), estilo="sans")
        larg = f_dir.getlength(canto_direito)
        _, t3, _, b3 = d.textbbox((0, 0), canto_direito, font=f_dir)
        d.text((x1 - pad - larg, y_cat + (b - t) - b3), canto_direito, font=f_dir, fill=apagado)
    y_fio = y_cat + (b - t) + round((22 if retrato else 16) * escala)
    d.rectangle([x0 + pad, y_fio, x1 - pad, y_fio], fill=apagado)

    largura = x1 - x0 - 2 * pad
    topo_titulo = y_fio + round((40 if retrato else 26) * escala)
    altura = y1 - pad - topo_titulo
    fonte_t, linhas, entre = _ajustar_titulo(
        titulo, largura, altura,
        maximo=round((100 if retrato else 60) * escala),
        minimo=round((44 if retrato else 30) * escala),
        max_linhas=7 if retrato else 4,
        preferida=fonte_preferida,
    )
    _, tt, _, bt = d.textbbox((0, 0), "Hg", font=fonte_t)
    bloco = (len(linhas) - 1) * entre + (bt - tt)
    y = max(topo_titulo, y1 - pad - bloco) - tt
    for linha in linhas:
        d.text((x0 + pad, y), linha, font=fonte_t, fill=texto_cor)
        y += entre


def desenhar_capa(
    titulo: str,
    categoria: str,
    cor: str,
    site: str,
    tamanho: tuple[int, int],
    dominio: str = "",
    data: datetime | None = None,
    fonte_preferida: str = "",
    rotulo_ia: bool = True,
) -> Image.Image:
    """Card editorial: cabeçalho do jornal em papel + bloco da editoria + crédito."""
    w, h = tamanho
    retrato = h > w
    escala = w / 1080 if retrato else w / 1200
    img = Image.new("RGB", tamanho, PAPEL)
    d = ImageDraw.Draw(img)
    margem = round((64 if retrato else 48) * escala)
    acento = cor_sobria(cor)

    y = _cabecalho(d, w, margem, margem if retrato else round(40 * escala), escala, site, data, dominio)
    rodape = round(118 * escala) if retrato else 0
    caixa = (margem, y + round((28 if retrato else 20) * escala), w - margem - 1, h - margem - rodape)
    _bloco(d, caixa, titulo, categoria, acento, escala, retrato, fonte_preferida,
           canto_direito="" if retrato else dominio)

    if retrato:
        f_forte = carregar_fonte(round(23 * escala), estilo="sans_forte")
        f_fino = carregar_fonte(round(19 * escala), estilo="sans")
        y_rod = caixa[3] + round(30 * escala)
        chamada = f"Leia a matéria completa em {dominio}" if dominio else f"Leia a matéria completa em {site}"
        d.text((margem, y_rod), chamada, font=f_forte, fill=TINTA)
        y_rod += round(38 * escala)
        partes = []
        if rotulo_ia:
            partes.append("Texto produzido com auxílio de IA; a fonte original é citada e linkada")
        partes.append(f"Arte: {site}")
        d.text((margem, y_rod), " · ".join(partes), font=f_fino, fill=CINZA)
    return img


def desenhar_arte(titulo: str, categoria: str, cor: str, site: str, tamanho: tuple[int, int], fonte_preferida: str = "") -> Image.Image:
    """Arte do site: o bloco da editoria sangrado (sem cabeçalho), com chapéu, manchete e crédito."""
    w, h = tamanho
    escala = w / 1200
    acento = cor_sobria(cor)
    img = Image.new("RGB", tamanho, acento)
    d = ImageDraw.Draw(img)
    _bloco(d, (0, 0, w - 1, h - 1), titulo, categoria, acento, escala, False, fonte_preferida,
           canto_direito=f"Arte: {site}")
    return img


def gerar_capas(
    destino: Path,
    slug: str,
    titulo: str,
    categoria: str,
    cor: str,
    site: str,
    dominio: str = "",
    data: datetime | None = None,
    fonte_preferida: str = "",
) -> dict[str, str]:
    """Gera todas as variações e devolve ``{tipo: caminho relativo a destino}``."""
    pasta = destino / slug
    pasta.mkdir(parents=True, exist_ok=True)
    social = desenhar_capa(titulo, categoria, cor, site, TAMANHO_SOCIAL, dominio, data, fonte_preferida)
    og = desenhar_capa(titulo, categoria, cor, site, TAMANHO_OG, dominio, data, fonte_preferida, rotulo_ia=False)
    social.save(pasta / "social.png", optimize=True)
    social.save(pasta / "social.jpg", quality=90, optimize=True, progressive=True)
    og.save(pasta / "og.png", optimize=True)
    arte = desenhar_arte(titulo, categoria, cor, site, TAMANHO_OG, fonte_preferida)
    arte.save(pasta / "capa.webp", quality=86, method=4)
    arte.resize(TAMANHO_MINI, Image.LANCZOS).save(pasta / "mini.webp", quality=84, method=4)
    return {
        "social": f"{slug}/social.png",
        "social_jpg": f"{slug}/social.jpg",
        "og": f"{slug}/og.png",
        "capa": f"{slug}/capa.webp",
        "mini": f"{slug}/mini.webp",
    }


def gerar_logo_svg(nome: str, cor: str) -> str:
    """Favicon SVG: a inicial do jornal em serifa, preta sobre papel, com o fio da cor de destaque."""
    inicial = (nome.strip()[:1] or "N").upper()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" fill="#f7f5f0"/>'
        f'<rect x="8" y="54" width="48" height="3" fill="{cor}"/>'
        '<text x="32" y="47" font-family="Georgia,\'Times New Roman\',serif" font-size="46" font-weight="700" '
        f'text-anchor="middle" fill="#121212">{inicial}</text></svg>'
    )


__all__ = ["gerar_capas", "desenhar_capa", "desenhar_arte", "carregar_fonte", "cor_sobria", "TAMANHO_SOCIAL",
           "TAMANHO_OG", "gerar_logo_svg"]
