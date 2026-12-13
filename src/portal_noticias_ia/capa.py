"""Etapa 3 — capas próprias geradas com Pillow (nenhuma imagem de terceiros é copiada).

Para cada matéria são gerados:

* ``social.png`` / ``social.jpg`` — 1080x1350 (retrato 4:5, ideal para Instagram/Facebook);
* ``og.png`` — 1200x630 (Open Graph / Twitter Card);
* ``capa.webp`` e ``mini.webp`` — versões leves para o site.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TAMANHO_SOCIAL = (1080, 1350)
TAMANHO_OG = (1200, 630)
TAMANHO_MINI = (640, 336)

_FONTES_NEGRITO = [
    "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
_FONTES_NORMAL = [
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]

_cache_fontes: dict[tuple[str, int, str], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def carregar_fonte(tamanho: int, negrito: bool = True, preferida: str = ""):
    chave = ("b" if negrito else "r", tamanho, preferida)
    if chave in _cache_fontes:
        return _cache_fontes[chave]
    candidatas = ([preferida] if preferida else []) + (_FONTES_NEGRITO if negrito else _FONTES_NORMAL)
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


def _rgb(cor: str) -> tuple[int, int, int]:
    cor = cor.lstrip("#")
    if len(cor) == 3:
        cor = "".join(c * 2 for c in cor)
    try:
        return int(cor[0:2], 16), int(cor[2:4], 16), int(cor[4:6], 16)
    except ValueError:
        return 37, 99, 235


def _misturar(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _gradiente(tamanho: tuple[int, int], cor: str) -> Image.Image:
    """Gradiente diagonal: cor da categoria → azul-noite, com brilho suave."""
    w, h = tamanho
    base = _rgb(cor)
    escuro = (10, 14, 28)
    inicio = _misturar(base, (255, 255, 255), 0.08)
    fim = _misturar(base, escuro, 0.82)
    # Gradiente calculado em baixa resolução e ampliado (rápido e suave).
    pw, ph = 64, max(2, round(64 * h / w))
    peq = Image.new("RGB", (pw, ph))
    px = peq.load()
    for y in range(ph):
        for x in range(pw):
            t = min(1.0, (x / pw) * 0.35 + (y / ph) * 0.85)
            px[x, y] = _misturar(inicio, fim, t)
    return peq.resize(tamanho, Image.BICUBIC)


def _decorar(img: Image.Image, semente: int) -> None:
    w, h = img.size
    camada = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    # Círculos concêntricos no canto (posição varia por matéria).
    cx = w * (0.75 + (semente % 20) / 100)
    cy = h * (0.12 + (semente % 13) / 100)
    for i, r in enumerate(range(int(w * 0.18), int(w * 0.9), int(w * 0.09))):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, max(8, 34 - i * 4)), width=2)
    # Grade de pontos sutil.
    passo = max(24, w // 36)
    for y in range(passo, h, passo):
        for x in range(passo, w, passo):
            if (x // passo + y // passo + semente) % 3 == 0:
                d.ellipse([x - 1.5, y - 1.5, x + 1.5, y + 1.5], fill=(255, 255, 255, 18))
    camada = camada.filter(ImageFilter.GaussianBlur(0.6))
    img.paste(camada, (0, 0), camada)
    # Vinheta inferior para legibilidade do texto.
    sombra = Image.new("L", (1, 256))
    for y in range(256):
        sombra.putpixel((0, y), int(200 * (y / 255) ** 1.8))
    sombra = sombra.resize((w, h))
    preto = Image.new("RGB", img.size, (5, 7, 15))
    img.paste(preto, (0, 0), sombra)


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
        fonte = carregar_fonte(tamanho, True, preferida)
        linhas = quebrar_linhas(texto, fonte, largura)
        entrelinha = int(tamanho * 1.16)
        if (len(linhas) <= max_linhas and len(linhas) * entrelinha <= altura) or tamanho <= minimo:
            if len(linhas) > max_linhas:
                linhas = linhas[:max_linhas]
                linhas[-1] = linhas[-1].rstrip(".,;:") + "…"
            return fonte, linhas, entrelinha
        tamanho -= 4


def _pilula(d: ImageDraw.ImageDraw, xy: tuple[int, int], texto: str, fonte, cor_fundo, cor_texto, pad=(22, 12)) -> int:
    x, y = xy
    l, t, r, b = d.textbbox((0, 0), texto, font=fonte)
    larg, alt = r - l + pad[0] * 2, b - t + pad[1] * 2
    d.rounded_rectangle([x, y, x + larg, y + alt], radius=alt // 2, fill=cor_fundo)
    d.text((x + pad[0] - l, y + pad[1] - t), texto, font=fonte, fill=cor_texto)
    return larg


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
    w, h = tamanho
    semente = int(hashlib.md5(titulo.encode("utf-8")).hexdigest()[:6], 16)
    img = _gradiente(tamanho, cor)
    _decorar(img, semente)
    d = ImageDraw.Draw(img)
    escala = min(w, h) / 1080
    margem = int(72 * escala) if h > w else int(64 * escala * 1.2)
    acento = _rgb(cor)

    # Topo: marca + categoria
    f_marca = carregar_fonte(int(34 * escala), True, fonte_preferida)
    d.rectangle([margem, margem + 4, margem + int(10 * escala), margem + int(42 * escala)], fill=(255, 255, 255))
    d.text((margem + int(24 * escala), margem), site.upper(), font=f_marca, fill=(255, 255, 255))
    f_cat = carregar_fonte(int(30 * escala), True, fonte_preferida)
    y_cat = margem + int(86 * escala)
    _pilula(d, (margem, y_cat), categoria.upper(), f_cat, (255, 255, 255), _misturar(acento, (0, 0, 0), 0.25))

    # Título
    retrato = h > w
    rodape = int(170 * escala) if retrato else int(118 * escala)
    topo_titulo = y_cat + int(110 * escala)
    area_h = h - topo_titulo - rodape - margem
    fonte_t, linhas, entre = _ajustar_titulo(
        titulo,
        w - margem * 2,
        area_h,
        maximo=int((96 if retrato else 66) * escala * (1 if retrato else 1.1)),
        minimo=int(40 * escala),
        max_linhas=7 if retrato else 4,
        preferida=fonte_preferida,
    )
    bloco = len(linhas) * entre
    y = (h - rodape - margem - bloco) if retrato else topo_titulo + max(0, (area_h - bloco) // 2)
    for linha in linhas:
        d.text((margem + 3, y + 3), linha, font=fonte_t, fill=(0, 0, 0))
        d.text((margem, y), linha, font=fonte_t, fill=(255, 255, 255))
        y += entre

    # Rodapé
    y_rod = h - margem - int(44 * escala)
    d.rectangle([margem, y_rod - int(26 * escala), margem + int(120 * escala), y_rod - int(20 * escala)], fill=acento)
    f_rod = carregar_fonte(int(28 * escala), False, fonte_preferida)
    esquerda = dominio or site
    if retrato:
        esquerda = f"Leia em {dominio}" if dominio else site
    d.text((margem, y_rod), esquerda, font=f_rod, fill=(226, 232, 240))
    if data is not None:
        txt = data.strftime("%d/%m/%Y")
        largura = d.textlength(txt, font=f_rod)
        d.text((w - margem - largura, y_rod), txt, font=f_rod, fill=(203, 213, 225))
    if rotulo_ia and retrato:
        f_ia = carregar_fonte(int(22 * escala), False, fonte_preferida)
        aviso = "Conteúdo produzido com auxílio de IA · fonte citada no site"
        d.text((margem, y_rod + int(40 * escala)), aviso, font=f_ia, fill=(148, 163, 184))
    return img


def desenhar_arte(titulo: str, categoria: str, cor: str, site: str, tamanho: tuple[int, int], fonte_preferida: str = "") -> Image.Image:
    """Arte do site (sem o título, que já aparece em HTML ao lado): gradiente + categoria em destaque."""
    w, h = tamanho
    semente = int(hashlib.md5(titulo.encode("utf-8")).hexdigest()[:6], 16)
    img = _gradiente(tamanho, cor)
    _decorar(img, semente)
    camada = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    escala = w / 1200
    margem = int(56 * escala)
    # Categoria grande e translúcida na base da imagem (sempre inteira, sem cortes).
    texto = categoria.upper()
    tam = int(h * 0.30)
    fonte = carregar_fonte(tam, True, fonte_preferida)
    while tam > 16 and fonte.getlength(texto) > w - 2 * margem:
        tam -= 4
        fonte = carregar_fonte(tam, True, fonte_preferida)
    l, t, r, b = d.textbbox((0, 0), texto, font=fonte)
    d.text((margem - l, h - margem - b), texto, font=fonte, fill=(255, 255, 255, 62))
    d.rectangle([margem, h - margem - (b - t) - int(30 * escala), margem + int(90 * escala),
                 h - margem - (b - t) - int(22 * escala)], fill=_rgb(cor) + (255,))
    # Marca discreta no topo.
    f_marca = carregar_fonte(max(12, int(26 * escala)), True, fonte_preferida)
    d.rectangle([margem, margem + 2, margem + max(3, int(8 * escala)), margem + int(30 * escala)], fill=(255, 255, 255, 235))
    d.text((margem + int(20 * escala), margem), site.upper(), font=f_marca, fill=(255, 255, 255, 235))
    img.paste(camada, (0, 0), camada)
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
    arte.save(pasta / "capa.webp", quality=82, method=4)
    arte.resize(TAMANHO_MINI, Image.LANCZOS).save(pasta / "mini.webp", quality=80, method=4)
    return {
        "social": f"{slug}/social.png",
        "social_jpg": f"{slug}/social.jpg",
        "og": f"{slug}/og.png",
        "capa": f"{slug}/capa.webp",
        "mini": f"{slug}/mini.webp",
    }


def gerar_logo_svg(nome: str, cor: str) -> str:
    """Favicon SVG simples com a inicial do site."""
    inicial = (nome.strip()[:1] or "N").upper()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="{cor}"/>'
        '<text x="32" y="44" font-family="Arial,Helvetica,sans-serif" font-size="36" font-weight="700" '
        f'text-anchor="middle" fill="#fff">{inicial}</text></svg>'
    )


__all__ = ["gerar_capas", "desenhar_capa", "desenhar_arte", "carregar_fonte", "TAMANHO_SOCIAL", "TAMANHO_OG", "gerar_logo_svg"]
