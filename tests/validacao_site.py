"""Validação do site gerado: HTML (html5lib estrito), links internos, JSON-LD, RSS, sitemap e busca.

Usado pelos testes e também direto na linha de comando para conferir uma pasta já gerada:

    python tests/validacao_site.py public https://exemplo.com.br
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import feedparser
import html5lib

CAMPOS_NEWSARTICLE = ("headline", "datePublished", "dateModified", "author", "publisher", "image", "mainEntityOfPage", "description")
NS_SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class _Coletor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []  # (tag, url)
        self.metas: dict[str, str] = {}
        self.jsonld: list[str] = []
        self._em_jsonld = False
        self._buffer: list[str] = []
        self.canonical = ""
        self.lang = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang") or ""
        for nome in ("href", "src"):
            if a.get(nome) is not None:
                self.links.append((tag, a[nome]))
        if a.get("srcset"):
            for parte in a["srcset"].split(","):
                if parte.strip():
                    self.links.append((tag, parte.strip().split()[0]))
        if tag == "meta":
            chave = a.get("property") or a.get("name")
            if chave:
                self.metas[chave] = a.get("content") or ""
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href") or ""
        if tag == "script" and a.get("type") == "application/ld+json":
            self._em_jsonld, self._buffer = True, []

    def handle_data(self, data):
        if self._em_jsonld:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._em_jsonld:
            self.jsonld.append("".join(self._buffer))
            self._em_jsonld = False


def _externo(url: str) -> bool:
    esquema = urlsplit(url).scheme
    return bool(esquema) or url.startswith(("//", "#", "mailto:", "data:", "javascript:"))


def resolver(pagina: Path, url: str, raiz: Path) -> Path:
    caminho = unquote(urlsplit(url).path)
    if caminho.startswith("/"):
        alvo = raiz / caminho.lstrip("/")
    else:
        alvo = (pagina.parent / caminho) if caminho else pagina
    if url.endswith("/") or alvo.is_dir():
        alvo = alvo / "index.html"
    return alvo.resolve()


@dataclass
class RelatorioValidacao:
    paginas_html: int = 0
    links_internos: int = 0
    artigos_jsonld: int = 0
    itens_rss: int = 0
    urls_sitemap: int = 0
    itens_busca: int = 0
    problemas: list[str] = field(default_factory=list)

    def resumo(self) -> str:
        return (f"{self.paginas_html} páginas HTML válidas (html5lib estrito), {self.links_internos} links internos ok, "
                f"{self.artigos_jsonld} JSON-LD NewsArticle ok, RSS com {self.itens_rss} itens, "
                f"sitemap com {self.urls_sitemap} URLs, índice de busca com {self.itens_busca} itens")


def validar_site(raiz: Path, url_site: str) -> RelatorioValidacao:
    raiz = Path(raiz).resolve()
    url_site = url_site.rstrip("/")
    rel = RelatorioValidacao()
    p = rel.problemas

    for obrig in ("index.html", "busca.html", "sobre.html", "404.html", "rss.xml", "sitemap.xml", "robots.txt",
                  "busca.json", "favicon.svg", "assets/style.css", "assets/site.js", "assets/busca.js",
                  "imagens/og-padrao.png"):
        if not (raiz / obrig).exists():
            p.append(f"arquivo obrigatório ausente: {obrig}")

    parser_estrito = html5lib.HTMLParser(strict=True)
    for pagina in sorted(raiz.rglob("*.html")):
        nome = pagina.relative_to(raiz).as_posix()
        texto = pagina.read_text(encoding="utf-8")
        try:
            parser_estrito.parse(texto)
        except Exception as exc:  # html5lib.html5parser.ParseError
            p.append(f"{nome}: HTML inválido: {exc}")
            continue
        rel.paginas_html += 1
        if not texto.lstrip().lower().startswith("<!doctype html>"):
            p.append(f"{nome}: sem <!doctype html>")
        c = _Coletor()
        c.feed(texto)
        if c.lang != "pt-BR":
            p.append(f"{nome}: <html lang> = {c.lang!r}")
        for chave in ("description", "viewport", "og:title", "og:image", "og:url", "twitter:card"):
            if not c.metas.get(chave):
                p.append(f"{nome}: meta {chave} ausente")
        if c.metas.get("og:image") and not c.metas["og:image"].startswith(url_site + "/"):
            p.append(f"{nome}: og:image não é absoluta: {c.metas['og:image']}")
        for tag, url in c.links:
            if _externo(url):
                continue
            alvo = resolver(pagina, url, raiz)
            if not alvo.exists():
                p.append(f"{nome}: link quebrado <{tag}> {url}")
            elif raiz not in alvo.parents and alvo != raiz:
                p.append(f"{nome}: link sai da pasta do site: {url}")
            else:
                rel.links_internos += 1
        if nome.startswith("noticia/"):
            if len(c.jsonld) != 1:
                p.append(f"{nome}: esperado 1 bloco JSON-LD, achei {len(c.jsonld)}")
                continue
            try:
                ld = json.loads(c.jsonld[0])
            except json.JSONDecodeError as exc:
                p.append(f"{nome}: JSON-LD inválido: {exc}")
                continue
            if ld.get("@context") != "https://schema.org" or ld.get("@type") != "NewsArticle":
                p.append(f"{nome}: JSON-LD não é NewsArticle")
            faltando = [k for k in CAMPOS_NEWSARTICLE if not ld.get(k)]
            if faltando:
                p.append(f"{nome}: JSON-LD sem {faltando}")
            if ld.get("mainEntityOfPage", {}).get("@id") != f"{url_site}/{nome}":
                p.append(f"{nome}: mainEntityOfPage não aponta para a própria página")
            if c.canonical != f"{url_site}/{nome}":
                p.append(f"{nome}: canonical incorreto {c.canonical}")
            if "Texto produzido com auxílio de IA a partir de" not in texto:
                p.append(f"{nome}: rótulo de IA ausente")
            fonte = ld.get("isBasedOn", "")
            if not fonte or f'href="{fonte}"' not in texto.replace("&amp;", "&"):
                p.append(f"{nome}: link para a fonte original ausente")
            for img in ld.get("image", []):
                if not (raiz / img.removeprefix(url_site + "/")).exists():
                    p.append(f"{nome}: imagem do JSON-LD não existe: {img}")
            rel.artigos_jsonld += 1

    # RSS
    try:
        ET.parse(raiz / "rss.xml")
        feed = feedparser.parse((raiz / "rss.xml").read_bytes())
        if feed.bozo:
            p.append(f"rss.xml: feedparser reclamou: {feed.bozo_exception}")
        rel.itens_rss = len(feed.entries)
        for e in feed.entries:
            if not e.link.startswith(url_site + "/noticia/"):
                p.append(f"rss.xml: link inesperado {e.link}")
            elif not (raiz / e.link.removeprefix(url_site + "/")).exists():
                p.append(f"rss.xml: item aponta para página inexistente {e.link}")
            if not e.get("published_parsed"):
                p.append(f"rss.xml: item sem pubDate válido: {e.link}")
    except (ET.ParseError, OSError) as exc:
        p.append(f"rss.xml inválido: {exc}")

    # Sitemap
    try:
        arvore = ET.parse(raiz / "sitemap.xml")
        locs = [u.findtext(f"{NS_SITEMAP}loc") for u in arvore.getroot().findall(f"{NS_SITEMAP}url")]
        rel.urls_sitemap = len(locs)
        for loc in locs:
            if not loc or not loc.startswith(url_site + "/"):
                p.append(f"sitemap.xml: loc fora do site: {loc}")
                continue
            caminho = loc.removeprefix(url_site + "/") or "index.html"
            if not (raiz / caminho).exists():
                p.append(f"sitemap.xml: página inexistente {loc}")
        if f"{url_site}/404.html" in locs:
            p.append("sitemap.xml: não deveria listar a 404")
    except (ET.ParseError, OSError) as exc:
        p.append(f"sitemap.xml inválido: {exc}")

    # Índice de busca
    try:
        indice = json.loads((raiz / "busca.json").read_text(encoding="utf-8"))
        rel.itens_busca = len(indice)
        for it in indice:
            for chave in ("u", "i"):
                if it.get(chave) and not (raiz / it[chave]).exists():
                    p.append(f"busca.json: {chave} aponta para arquivo inexistente: {it[chave]}")
    except (ValueError, OSError) as exc:
        p.append(f"busca.json inválido: {exc}")

    robots = (raiz / "robots.txt").read_text(encoding="utf-8") if (raiz / "robots.txt").exists() else ""
    if f"Sitemap: {url_site}/sitemap.xml" not in robots:
        p.append("robots.txt sem a linha Sitemap")
    return rel


if __name__ == "__main__":
    pasta = Path(sys.argv[1] if len(sys.argv) > 1 else "public")
    url = sys.argv[2] if len(sys.argv) > 2 else "https://exemplo.com.br"
    r = validar_site(pasta, url)
    print(r.resumo())
    for prob in r.problemas:
        print("PROBLEMA:", prob)
    sys.exit(1 if r.problemas else 0)
