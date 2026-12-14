"""Etapa 4 — geração do site estático com Jinja2.

O site usa somente links **relativos**, então funciona na raiz de um domínio, em subpasta
(GitHub Pages de projeto) e até abrindo os arquivos direto do disco. A exceção é a 404, que
usa caminhos a partir da raiz de ``site.url`` porque o servidor a entrega em qualquer endereço. URLs absolutas
(canonical, Open Graph, RSS, sitemap) usam ``site.url`` do config.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import format_datetime
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import REPO_URL, __version__
from .capa import gerar_logo_svg
from .config import Categoria, Config
from .markdown_simples import para_html, para_texto
from .modelos_dados import Artigo
from .texto import resumir, tempo_leitura
from .util import fuso

MARCADOR = ".portal-noticias-ia"
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]
DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]


class ErroSite(Exception):
    pass


def data_extenso(dt: datetime, com_hora: bool = True) -> str:
    base = f"{dt.day} de {MESES[dt.month - 1]} de {dt.year}"
    return f"{base}, {dt:%H:%M}" if com_hora else base


def data_capitulo(dt: datetime) -> str:
    return f"{DIAS[dt.weekday()].capitalize()}, {dt.day} de {MESES[dt.month - 1]} de {dt.year}"


def _pasta_pacote(nome: str) -> Path:
    return Path(str(resources.files("portal_noticias_ia") / nome))


@dataclass
class ResultadoSite:
    saida: Path
    paginas: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.paginas)


class GeradorSite:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.env = Environment(
            loader=FileSystemLoader(str(_pasta_pacote("templates"))),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.tz = fuso(cfg.site.fuso)
        self.categorias = {c.slug: c for c in cfg.categorias}
        self._css_v = "0"

    # ---- utilidades ---------------------------------------------------
    def _categoria(self, slug: str) -> Categoria:
        return self.categorias.get(slug) or Categoria(nome=slug.replace("-", " ").title(), slug=slug)

    def url_abs(self, caminho: str) -> str:
        return f"{self.cfg.site.url}/{caminho.lstrip('/')}"

    def _vm(self, a: Artigo) -> dict:
        """'View model' de um artigo para os templates."""
        local = a.criado_em.astimezone(self.tz)
        cat = self._categoria(a.categoria)
        img = lambda tipo: f"imagens/{a.imagens[tipo]}" if tipo in a.imagens else ""  # noqa: E731
        return {
            "id": a.id,
            "slug": a.slug,
            "titulo": a.titulo,
            "subtitulo": a.subtitulo,
            "html": para_html(a.corpo_md),
            "texto": para_texto(a.corpo_md),
            "url": f"noticia/{a.slug}.html",
            "url_abs": self.url_abs(f"noticia/{a.slug}.html"),
            "categoria": cat,
            "tags": a.tags,
            "data": local,
            "data_iso": local.isoformat(timespec="seconds"),
            "data_fmt": data_extenso(local),
            "data_curta": f"{local:%d/%m/%Y %H:%M}",
            "leitura": tempo_leitura(a.corpo_md),
            "fonte_nome": a.fonte_nome,
            "fonte_url": a.fonte_url,
            "rotulo_ia": a.rotulo_ia,
            "provedor": a.provedor,
            "modelo": a.modelo,
            "img_capa": img("capa"),
            "img_mini": img("mini"),
            "img_og": img("og"),
            "img_social": img("social_jpg"),
        }

    def _contexto(self, raiz: str, titulo: str, descricao: str, caminho: str, imagem: str = "", tipo: str = "website") -> dict:
        site = self.cfg.site
        return {
            "site": site,
            "categorias": self.cfg.categorias,
            "raiz": raiz,
            "titulo_pagina": titulo,
            "descricao": resumir(descricao, 158),
            "canonical": self.url_abs(caminho) if caminho else site.url + "/",
            "og_imagem": self.url_abs(imagem) if imagem else self.url_abs("imagens/og-padrao.png"),
            "og_tipo": tipo,
            "hoje": data_capitulo(datetime.now(self.tz)),
            "ano": datetime.now(self.tz).year,
            "versao": __version__,
            "repo_url": REPO_URL,
            "css_v": self._css_v,
            "caminho": caminho,
        }

    def _render(self, template: str, destino: Path, **ctx) -> None:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(self.env.get_template(template).render(**ctx), encoding="utf-8")

    # ---- preparação da pasta -----------------------------------------
    def _preparar_saida(self, saida: Path) -> None:
        if saida.exists() and any(saida.iterdir()):
            if not (saida / MARCADOR).exists():
                raise ErroSite(
                    f"a pasta de saída {saida} não está vazia e não foi criada pelo Portal de Notícias IA; "
                    "por segurança ela não será apagada. Escolha outra pasta em [site].saida."
                )
            # Apaga o conteúdo, não a pasta: ela pode ser um volume montado (Docker) servido pelo nginx.
            for filho in saida.iterdir():
                if filho.is_dir() and not filho.is_symlink():
                    shutil.rmtree(filho)
                else:
                    filho.unlink()
        saida.mkdir(parents=True, exist_ok=True)
        (saida / MARCADOR).write_text("Gerado pelo Portal de Notícias IA. Esta pasta é recriada a cada build.\n", encoding="utf-8")

    def _copiar_estaticos(self, saida: Path) -> None:
        assets = saida / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        estaticos = _pasta_pacote("static")
        hash_css = hashlib.sha1()
        # Copia recursivamente (inclui as fontes em static/fontes/) e usa o conteúdo como versão do cache.
        for arq in sorted(estaticos.rglob("*")):
            if arq.is_file() and "__pycache__" not in arq.parts:
                rel = arq.relative_to(estaticos)
                dados = arq.read_bytes()
                hash_css.update(rel.as_posix().encode())
                hash_css.update(dados)
                (assets / rel).parent.mkdir(parents=True, exist_ok=True)
                (assets / rel).write_bytes(dados)
        self._css_v = hash_css.hexdigest()[:8]
        cor = self.cfg.site.cor_destaque
        (saida / "favicon.svg").write_text(gerar_logo_svg(self.cfg.site.nome, cor), encoding="utf-8")

    def _copiar_imagens(self, saida: Path, artigos: list[Artigo]) -> None:
        origem = self.cfg.dir_midia
        destino = saida / "imagens"
        destino.mkdir(parents=True, exist_ok=True)
        for a in artigos:
            for rel in a.imagens.values():
                src = origem / rel
                if src.exists():
                    (destino / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, destino / rel)
        self._og_padrao(destino / "og-padrao.png")

    def _og_padrao(self, caminho: Path) -> None:
        from .capa import TAMANHO_OG, desenhar_capa

        img = desenhar_capa(self.cfg.site.slogan, "Notícias", self.cfg.site.cor_destaque, self.cfg.site.nome, TAMANHO_OG,
                            urlsplit(self.cfg.site.url).netloc, None, self.cfg.site.fonte_ttf, rotulo_ia=False)
        img.save(caminho, optimize=True)

    # ---- JSON-LD ------------------------------------------------------
    def json_ld(self, vm: dict) -> str:
        site = self.cfg.site
        dados = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": vm["titulo"][:110],
            "description": vm["subtitulo"],
            "image": [self.url_abs(vm["img_og"])] if vm["img_og"] else [],
            "datePublished": vm["data_iso"],
            "dateModified": vm["data_iso"],
            "author": {"@type": "Organization", "name": site.autor, "url": site.url + "/"},
            "publisher": {
                "@type": "Organization",
                "name": site.nome,
                "logo": {"@type": "ImageObject", "url": self.url_abs("favicon.svg")},
            },
            "mainEntityOfPage": {"@type": "WebPage", "@id": vm["url_abs"]},
            "articleSection": vm["categoria"].nome,
            "keywords": ", ".join(vm["tags"]),
            "inLanguage": site.idioma,
            "isBasedOn": vm["fonte_url"],
            "citation": {"@type": "CreativeWork", "name": vm["fonte_nome"], "url": vm["fonte_url"]},
        }
        return json.dumps(dados, ensure_ascii=False, indent=2).replace("</", "<\\/")

    # ---- build --------------------------------------------------------
    def construir(self, artigos: list[Artigo]) -> ResultadoSite:
        saida = self.cfg.dir_saida
        self._preparar_saida(saida)
        self._copiar_estaticos(saida)
        self._copiar_imagens(saida, artigos)
        res = ResultadoSite(saida)
        vms = [self._vm(a) for a in sorted(artigos, key=lambda a: a.criado_em, reverse=True)]
        site = self.cfg.site

        # Home
        por_cat = {c.slug: [v for v in vms if v["categoria"].slug == c.slug] for c in self.cfg.categorias}
        # Primeira página como a de um jornal: manchete + duas chamadas abaixo dela, coluna de
        # chamadas à direita e a lista "Últimas" à esquerda (o que sobrar, em ordem cronológica).
        destaque = vms[:1]
        secundarias = vms[1:5]
        coluna = vms[5:8]
        ultimas = vms[8:15]
        # Nas seções por editoria, as matérias que ainda não apareceram no alto da página vêm primeiro.
        no_alto = {v["slug"] for v in vms[:8]}
        secoes = {slug: sorted(lista, key=lambda v: v["slug"] in no_alto) for slug, lista in por_cat.items()}
        ctx = self._contexto("", f"{site.nome} — {site.slogan}", site.descricao, "")
        self._render(
            "index.html", saida / "index.html", **ctx,
            destaque=destaque[0] if destaque else None, secundarias=secundarias, coluna=coluna, ultimas=ultimas,
            mais_recentes=vms[:6], por_categoria=secoes, total=len(vms),
        )
        res.paginas.append("index.html")

        # Categorias (paginadas)
        n = site.itens_por_pagina
        for cat in self.cfg.categorias:
            lista = por_cat.get(cat.slug, [])
            paginas = max(1, -(-len(lista) // n))
            for p in range(1, paginas + 1):
                nome = f"{cat.slug}.html" if p == 1 else f"{cat.slug}-{p}.html"
                caminho = f"categoria/{nome}"
                ctx = self._contexto("../", f"{cat.nome} — {site.nome}", cat.descricao or f"Últimas notícias de {cat.nome}.", caminho)
                self._render(
                    "categoria.html", saida / caminho, **ctx, cat=cat, artigos=lista[(p - 1) * n : p * n],
                    pagina=p, paginas=paginas,
                    anterior=(f"{cat.slug}.html" if p == 2 else f"{cat.slug}-{p - 1}.html") if p > 1 else "",
                    proxima=f"{cat.slug}-{p + 1}.html" if p < paginas else "",
                    mais_recentes=vms[:6],
                )
                res.paginas.append(caminho)

        # Artigos
        for vm in vms:
            caminho = vm["url"]
            relacionados = [v for v in por_cat.get(vm["categoria"].slug, []) if v["slug"] != vm["slug"]][:3]
            if len(relacionados) < 3:
                relacionados += [v for v in vms if v["slug"] != vm["slug"] and v not in relacionados][: 3 - len(relacionados)]
            ctx = self._contexto("../", f"{vm['titulo']} — {site.nome}", vm["subtitulo"], caminho, vm["img_og"], "article")
            self._render(
                "artigo.html", saida / caminho, **ctx, a=vm, relacionados=relacionados, json_ld=self.json_ld(vm),
                mais_recentes=vms[:6],
            )
            res.paginas.append(caminho)

        # Busca, sobre e 404
        ctx = self._contexto("", f"Buscar — {site.nome}", f"Busque nas notícias publicadas em {site.nome}.", "busca.html")
        self._render("busca.html", saida / "busca.html", **ctx)
        ctx = self._contexto("", f"Sobre e política editorial — {site.nome}", "Como este portal funciona, uso de IA, fontes e correções.", "sobre.html")
        self._render("sobre.html", saida / "sobre.html", **ctx)
        # A 404 é servida em qualquer caminho (ex.: /noticia/x/y), então usa links absolutos a partir da raiz do site.
        raiz_404 = urlsplit(site.url).path.rstrip("/") + "/"
        ctx = self._contexto(raiz_404, f"Página não encontrada — {site.nome}", "A página procurada não existe.", "404.html")
        self._render("404.html", saida / "404.html", **ctx, mais_recentes=vms[:6])
        res.paginas += ["busca.html", "sobre.html", "404.html"]

        self._indice_busca(saida, vms)
        self._rss(saida, vms[:30])
        self._sitemap(saida, res.paginas, vms)
        (saida / "robots.txt").write_text(
            f"User-agent: *\nAllow: /\n\nSitemap: {self.url_abs('sitemap.xml')}\n", encoding="utf-8"
        )
        return res

    def _indice_busca(self, saida: Path, vms: list[dict]) -> None:
        indice = [
            {
                "t": v["titulo"], "s": v["subtitulo"], "c": v["categoria"].nome, "u": v["url"],
                "d": v["data_curta"], "i": v["img_mini"], "g": v["tags"],
            }
            for v in vms
        ]
        texto = json.dumps(indice, ensure_ascii=False, separators=(",", ":"))
        (saida / "busca.json").write_text(texto, encoding="utf-8")
        # Cópia em JS para funcionar também ao abrir o site direto do disco (file://).
        (saida / "assets" / "busca-dados.js").write_text("window.__BUSCA=" + texto.replace("</", "<\\/") + ";", encoding="utf-8")

    def _rss(self, saida: Path, vms: list[dict]) -> None:
        site = self.cfg.site
        agora = datetime.now(timezone.utc)
        itens = []
        for v in vms:
            descricao = f"{v['subtitulo']} — {v['rotulo_ia']} ({v['fonte_url']})."
            enclosure = ""
            if v["img_og"]:
                enclosure = f'<enclosure url="{xml_escape(self.url_abs(v["img_og"]))}" type="image/png" length="0"/>'
            cats = "".join(f"<category>{xml_escape(t)}</category>" for t in [v["categoria"].nome])
            itens.append(
                "<item>"
                f"<title>{xml_escape(v['titulo'])}</title>"
                f"<link>{xml_escape(v['url_abs'])}</link>"
                f"<guid isPermaLink=\"true\">{xml_escape(v['url_abs'])}</guid>"
                f"<pubDate>{format_datetime(v['data'])}</pubDate>"
                f"<description>{xml_escape(descricao)}</description>"
                f"{cats}{enclosure}"
                "</item>"
            )
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
            f"<title>{xml_escape(site.nome)}</title>"
            f"<link>{xml_escape(site.url)}/</link>"
            f"<description>{xml_escape(site.descricao)}</description>"
            f"<language>{xml_escape(site.idioma.lower())}</language>"
            f"<lastBuildDate>{format_datetime(agora)}</lastBuildDate>"
            f'<atom:link href="{xml_escape(self.url_abs("rss.xml"))}" rel="self" type="application/rss+xml"/>'
            + "".join(itens)
            + "</channel></rss>\n"
        )
        (saida / "rss.xml").write_text(xml, encoding="utf-8")

    def _sitemap(self, saida: Path, paginas: list[str], vms: list[dict]) -> None:
        datas = {v["url"]: v["data_iso"] for v in vms}
        hoje = datetime.now(self.tz).isoformat(timespec="seconds")
        urls = []
        for p in paginas:
            if p == "404.html":
                continue
            loc = self.cfg.site.url + "/" if p == "index.html" else self.url_abs(p)
            urls.append(f"<url><loc>{xml_escape(loc)}</loc><lastmod>{datas.get(p, hoje)}</lastmod></url>")
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(urls) + "</urlset>\n"
        )
        (saida / "sitemap.xml").write_text(xml, encoding="utf-8")


def construir_site(cfg: Config, artigos: list[Artigo]) -> ResultadoSite:
    return GeradorSite(cfg).construir(artigos)
