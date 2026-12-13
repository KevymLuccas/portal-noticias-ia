"""Utilitários de texto: slugs, normalização, similaridade e detecção de cópia."""

from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_PALAVRA = re.compile(r"[0-9a-zà-öø-ÿ]+(?:[-'][0-9a-zà-öø-ÿ]+)*", re.IGNORECASE)
_TAGS_HTML = re.compile(r"<[^>]+>")
_ESPACOS = re.compile(r"\s+")

# Parâmetros de rastreamento removidos ao normalizar URLs.
_PARAMS_RASTREIO = re.compile(r"^(utm_.*|fbclid|gclid|mc_cid|mc_eid|ref|cmpid|xtor)$", re.IGNORECASE)

STOPWORDS = frozenset(
    "a o as os um uma uns umas de do da dos das em no na nos nas por para com sem e ou que "
    "se ao aos à às é foi ser são the of to in and for on with at by from is are was".split()
)


def remover_acentos(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def slugify(texto: str, max_len: int = 80) -> str:
    base = remover_acentos(texto).lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    if len(base) > max_len:
        base = base[:max_len].rsplit("-", 1)[0] or base[:max_len]
    return base or "item"


def limpar_html(texto: str) -> str:
    """Remove tags HTML e entidades, colapsando espaços."""
    sem_tags = _TAGS_HTML.sub(" ", texto or "")
    return _ESPACOS.sub(" ", html.unescape(sem_tags)).strip()


def palavras(texto: str) -> list[str]:
    """Lista de palavras normalizadas (minúsculas, sem acento, sem pontuação)."""
    return [remover_acentos(p).lower() for p in _PALAVRA.findall(texto or "")]


def normalizar_titulo(titulo: str) -> str:
    return " ".join(palavras(titulo))


def similaridade_titulos(a: str, b: str) -> float:
    """Similaridade 0..1 combinando SequenceMatcher e Jaccard de palavras relevantes."""
    na, nb = normalizar_titulo(a), normalizar_titulo(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ca = {p for p in na.split() if p not in STOPWORDS}
    cb = {p for p in nb.split() if p not in STOPWORDS}
    jac = len(ca & cb) / len(ca | cb) if ca and cb else 0.0
    return max(seq, jac)


def normalizar_url(url: str) -> str:
    """Normaliza a URL para deduplicação (esquema/host minúsculos, sem rastreamento, sem fragmento)."""
    url = (url or "").strip()
    if not url:
        return ""
    partes = urlsplit(url)
    esquema = (partes.scheme or "https").lower()
    if esquema == "http":
        esquema = "https"
    host = partes.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    caminho = partes.path or "/"
    if len(caminho) > 1:
        caminho = caminho.rstrip("/")
    query = urlencode(sorted((k, v) for k, v in parse_qsl(partes.query) if not _PARAMS_RASTREIO.match(k)))
    return urlunsplit((esquema, host, caminho, query, ""))


def maior_trecho_copiado(gerado: str, fonte: str) -> tuple[int, str]:
    """Retorna (tamanho, trecho) da maior sequência de palavras consecutivas de ``gerado``
    que também aparece, na mesma ordem, em ``fonte``.

    Implementação por programação dinâmica (substring comum mais longa em nível de palavra),
    O(n*m) em tempo e O(m) em memória — suficiente para artigos de notícia.
    """
    g = palavras(gerado)
    f = palavras(fonte)
    if not g or not f:
        return 0, ""
    melhor, fim = 0, 0
    anterior = [0] * (len(f) + 1)
    for i in range(1, len(g) + 1):
        atual = [0] * (len(f) + 1)
        gi = g[i - 1]
        for j in range(1, len(f) + 1):
            if gi == f[j - 1]:
                v = anterior[j - 1] + 1
                atual[j] = v
                if v > melhor:
                    melhor, fim = v, i
        anterior = atual
    return melhor, " ".join(g[fim - melhor : fim])


def copia_excessiva(gerado: str, fonte: str, limite: int = 25) -> tuple[bool, int, str]:
    """``True`` se o texto gerado repete mais de ``limite`` palavras consecutivas da fonte."""
    tamanho, trecho = maior_trecho_copiado(gerado, fonte)
    return tamanho > limite, tamanho, trecho


def tempo_leitura(texto: str, ppm: int = 200) -> int:
    return max(1, round(len(palavras(texto)) / ppm))


def resumir(texto: str, limite: int = 160) -> str:
    texto = _ESPACOS.sub(" ", texto or "").strip()
    if len(texto) <= limite:
        return texto
    corte = texto[: limite - 1].rsplit(" ", 1)[0].rstrip(",.;:-")
    return corte + "…"


def hashtag(texto: str) -> str:
    partes = re.findall(r"[0-9A-Za-z]+", remover_acentos(texto))
    if not partes:
        return ""
    return "#" + "".join(p[:1].upper() + p[1:] for p in partes)
