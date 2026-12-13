"""Webhook genérico: envia cada matéria como JSON para qualquer URL (Zapier, Make, n8n, seu backend...)."""

from __future__ import annotations

import os

import httpx

from ..config import WebhookCfg
from ..util import ErroTransitorio, com_retentativas, http_transitorio
from .base import ErroPublicacao, Postagem, Publicador, ResultadoPostagem, mensagem_erro

ENV_TOKEN = "WEBHOOK_TOKEN"


class PublicadorWebhook(Publicador):
    nome = "webhook"

    def __init__(self, cfg: WebhookCfg, http: httpx.Client | None = None, url_site: str = "", dormir=None,
                 user_agent: str = "PortalNoticiasIA/1.0"):
        if not cfg.url:
            raise ErroPublicacao("configure [redes.webhook].url")
        self.cfg = cfg
        self.url_site = url_site.rstrip("/")
        self._http_proprio = http is None
        self.http = http or httpx.Client(timeout=30, follow_redirects=True)
        self._dormir = dormir
        self.user_agent = user_agent

    def payload(self, p: Postagem) -> dict:
        a = p.artigo
        img = lambda tipo: f"{self.url_site}/imagens/{a.imagens[tipo]}" if tipo in a.imagens else None  # noqa: E731
        return {
            "evento": "artigo.publicado",
            "titulo": a.titulo,
            "subtitulo": a.subtitulo,
            "url": p.link,
            "legenda": p.legenda,
            "categoria": a.categoria,
            "tags": a.tags,
            "imagem_social_url": img("social_jpg"),
            "imagem_og_url": img("og"),
            "fonte": {"nome": a.fonte_nome, "url": a.fonte_url},
            "rotulo_ia": a.rotulo_ia,
            "criado_em": a.criado_em.isoformat(),
            "agendar_para": p.agendar_para.isoformat() if p.agendar_para else None,
        }

    def publicar(self, postagem: Postagem) -> ResultadoPostagem:
        headers = {"User-Agent": self.user_agent, **self.cfg.headers}
        token = os.environ.get(ENV_TOKEN, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        def _uma() -> httpx.Response:
            r = self.http.post(self.cfg.url, json=self.payload(postagem), headers=headers)
            if http_transitorio(r):
                raise ErroTransitorio(mensagem_erro(r))
            return r

        extra = {"dormir": self._dormir} if self._dormir else {}
        try:
            r = com_retentativas(_uma, tentativas=3, descricao="webhook", **extra)
        except (ErroTransitorio, httpx.HTTPError) as exc:
            return ResultadoPostagem(False, f"webhook: {exc}")
        if not 200 <= r.status_code < 300:
            return ResultadoPostagem(False, f"webhook: {mensagem_erro(r)}")
        return ResultadoPostagem(True, f"webhook HTTP {r.status_code}")
