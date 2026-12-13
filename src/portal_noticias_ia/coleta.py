"""Etapa 1 — coleta de notícias em feeds RSS/Atom, com deduplicação."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import feedparser
import httpx

from .banco import Banco
from .config import Config, Feed
from .modelos_dados import ItemFeed
from .texto import limpar_html, normalizar_url, similaridade_titulos
from .util import ErroTransitorio, com_retentativas, http_transitorio, log


@dataclass
class ResultadoColeta:
    novos: dict[str, int] = field(default_factory=dict)  # categoria -> itens novos
    lidos: dict[str, int] = field(default_factory=dict)  # categoria -> itens lidos nos feeds
    duplicados: int = 0
    antigos: int = 0
    erros: list[str] = field(default_factory=list)

    @property
    def total_novos(self) -> int:
        return sum(self.novos.values())


def _eh_local(url: str) -> bool:
    return not urlsplit(url).scheme.startswith("http")


def baixar_feed(feed: Feed, cfg: Config, cliente: httpx.Client) -> bytes:
    """Baixa o feed (ou lê o arquivo local, útil para testes e para o modo demo)."""
    if _eh_local(feed.url):
        caminho = url2pathname(urlsplit(feed.url).path) if feed.url.startswith("file://") else feed.url
        return cfg.caminho(caminho).read_bytes()

    def _get() -> bytes:
        r = cliente.get(feed.url, headers={"User-Agent": cfg.coleta.user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"})
        if http_transitorio(r):
            raise ErroTransitorio(f"HTTP {r.status_code}")
        r.raise_for_status()
        return r.content

    return com_retentativas(_get, tentativas=3, base=1.0, descricao=f"feed {feed.url}")


def _data_entrada(entrada: feedparser.FeedParserDict) -> datetime | None:
    for chave in ("published_parsed", "updated_parsed", "created_parsed"):
        valor = entrada.get(chave)
        if valor:
            return datetime.fromtimestamp(calendar.timegm(valor), tz=timezone.utc)
    return None


def interpretar_feed(conteudo: bytes, categoria: str, nome_fonte: str = "", max_itens: int = 15) -> list[ItemFeed]:
    """Converte o XML do feed em :class:`ItemFeed` (sem acessar a rede)."""
    dados = feedparser.parse(conteudo)
    fonte = nome_fonte or limpar_html(dados.feed.get("title", "")) or "Fonte"
    itens: list[ItemFeed] = []
    for entrada in dados.entries[:max_itens]:
        link = (entrada.get("link") or "").strip()
        titulo = limpar_html(entrada.get("title", ""))
        if not link or not titulo:
            continue
        resumo = entrada.get("summary") or ""
        if not resumo and entrada.get("content"):
            resumo = entrada.content[0].get("value", "")
        itens.append(
            ItemFeed(
                url=link,
                url_norm=normalizar_url(link),
                titulo=titulo,
                resumo=limpar_html(resumo)[:4000],
                categoria=categoria,
                fonte=fonte,
                publicado_em=_data_entrada(entrada),
            )
        )
    return itens


def coletar(cfg: Config, banco: Banco, cliente: httpx.Client | None = None, agora: datetime | None = None) -> ResultadoColeta:
    """Lê todos os feeds configurados e grava os itens novos no banco."""
    agora = agora or datetime.now(timezone.utc)
    resultado = ResultadoColeta()
    proprio = cliente is None
    cliente = cliente or httpx.Client(timeout=cfg.coleta.timeout_segundos, follow_redirects=True)
    titulos = banco.titulos_recentes(600)
    limite_idade = timedelta(hours=cfg.coleta.idade_maxima_horas) if cfg.coleta.idade_maxima_horas else None
    try:
        for cat in cfg.categorias:
            resultado.novos.setdefault(cat.slug, 0)
            resultado.lidos.setdefault(cat.slug, 0)
            for feed in cat.feeds:
                try:
                    conteudo = baixar_feed(feed, cfg, cliente)
                    itens = interpretar_feed(conteudo, cat.slug, feed.nome, cfg.coleta.max_itens_por_feed)
                except Exception as exc:  # um feed com problema não derruba os outros
                    msg = f"{feed.url}: {exc}"
                    resultado.erros.append(msg)
                    log.warning("falha ao ler feed %s", msg)
                    continue
                resultado.lidos[cat.slug] += len(itens)
                for item in itens:
                    if limite_idade and item.publicado_em and agora - item.publicado_em > limite_idade:
                        resultado.antigos += 1
                        continue
                    if banco.existe_url(item.url_norm):
                        resultado.duplicados += 1
                        continue
                    if any(similaridade_titulos(item.titulo, t) >= cfg.coleta.similaridade_titulo for t in titulos):
                        item.status = "duplicado"
                        banco.inserir_item(item, agora)
                        resultado.duplicados += 1
                        continue
                    banco.inserir_item(item, agora)
                    titulos.insert(0, item.titulo)
                    resultado.novos[cat.slug] += 1
                log.info("feed %s: %d itens lidos", _rotulo(feed), len(itens))
    finally:
        if proprio:
            cliente.close()
    return resultado


def _rotulo(feed: Feed) -> str:
    return feed.nome or (Path(feed.url).name if _eh_local(feed.url) else urlsplit(feed.url).netloc)
