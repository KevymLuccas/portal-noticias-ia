"""Leitura do texto principal da página original — somente quando o robots.txt permite.

O texto extraído serve apenas de **contexto** para a IA e de base para a verificação de
cópia; ele nunca é publicado.
"""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .util import log

_IGNORAR = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "figure", "button"}


class _ExtratorParagrafos(HTMLParser):
    """Extrator simples: junta os <p> de <article> (ou do <body>, se não houver article)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignorando = 0
        self._em_p = 0
        self._em_article = 0
        self._atual: list[str] = []
        self.paragrafos: list[tuple[bool, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORAR:
            self._ignorando += 1
        elif tag == "article":
            self._em_article += 1
        elif tag == "p" and not self._ignorando:
            self._em_p += 1
            self._atual = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORAR and self._ignorando:
            self._ignorando -= 1
        elif tag == "article" and self._em_article:
            self._em_article -= 1
        elif tag == "p" and self._em_p:
            self._em_p -= 1
            texto = " ".join("".join(self._atual).split())
            if len(texto) >= 40:
                self.paragrafos.append((self._em_article > 0, texto))
            self._atual = []

    def handle_data(self, data: str) -> None:
        if self._em_p and not self._ignorando:
            self._atual.append(data)


def extrair_texto_html(html: str) -> str:
    try:
        import trafilatura  # type: ignore[import-not-found]

        texto = trafilatura.extract(html, include_comments=False, include_tables=False)
        if texto and len(texto) > 200:
            return texto.strip()
    except ImportError:
        pass
    except Exception:  # pragma: no cover - falha interna da lib
        pass
    p = _ExtratorParagrafos()
    p.feed(html)
    no_article = [t for dentro, t in p.paragrafos if dentro]
    escolhidos = no_article if len(no_article) >= 2 else [t for _, t in p.paragrafos]
    return "\n\n".join(escolhidos)


class LeitorPaginas:
    """Busca páginas respeitando robots.txt, com User-Agent identificável e cache por domínio."""

    def __init__(self, cliente: httpx.Client, user_agent: str, respeitar_robots: bool = True):
        self.cliente = cliente
        self.user_agent = user_agent
        self.respeitar_robots = respeitar_robots
        self._robots: dict[str, RobotFileParser | None] = {}

    def permitido(self, url: str) -> bool:
        if not self.respeitar_robots:
            return True
        partes = urlsplit(url)
        origem = f"{partes.scheme}://{partes.netloc}"
        if origem not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                r = self.cliente.get(origem + "/robots.txt", headers={"User-Agent": self.user_agent})
                if r.status_code in (401, 403):
                    rp.disallow_all = True  # type: ignore[union-attr]
                elif r.status_code >= 400:
                    rp.allow_all = True  # type: ignore[union-attr]
                else:
                    rp.parse(r.text.splitlines())  # type: ignore[union-attr]
            except httpx.HTTPError:
                rp = None  # sem robots acessível: por prudência, não buscamos a página
            self._robots[origem] = rp
        rp = self._robots[origem]
        return bool(rp and rp.can_fetch(self.user_agent, url))

    def texto_principal(self, url: str, max_caracteres: int = 6000) -> str:
        if not url.startswith(("http://", "https://")):
            return ""
        if not self.permitido(url):
            log.info("robots.txt não permite ler %s; usando só o resumo do feed", url)
            return ""
        try:
            r = self.cliente.get(url, headers={"User-Agent": self.user_agent, "Accept": "text/html"})
            if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
                return ""
            return extrair_texto_html(r.text)[:max_caracteres]
        except httpx.HTTPError as exc:
            log.info("não foi possível ler %s (%s)", url, exc)
            return ""
