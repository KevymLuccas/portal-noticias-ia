"""Publicadores de redes sociais: ``automafantt`` (recomendado), ``meta`` e ``webhook``."""

from __future__ import annotations

from ..config import Config
from .base import ErroPublicacao, Postagem, Publicador, ResultadoPostagem


def criar_publicador(nome: str, cfg: Config) -> Publicador:
    ua = cfg.coleta.user_agent
    if nome == "automafantt":
        from .automafantt import PublicadorAutomaFantt

        return PublicadorAutomaFantt(cfg.redes.automafantt, user_agent=ua)
    if nome == "meta":
        from .meta import PublicadorMeta

        return PublicadorMeta(cfg.redes.meta, user_agent=ua)
    if nome == "webhook":
        from .webhook import PublicadorWebhook

        return PublicadorWebhook(cfg.redes.webhook, url_site=cfg.site.url, user_agent=ua)
    raise ErroPublicacao(f"rede desconhecida: {nome}")


__all__ = ["criar_publicador", "Postagem", "Publicador", "ResultadoPostagem", "ErroPublicacao"]
