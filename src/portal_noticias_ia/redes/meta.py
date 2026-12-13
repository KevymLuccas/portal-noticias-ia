"""Publicação direta no Facebook e no Instagram pela **Meta Graph API** (API oficial).

* Página do Facebook: ``POST /{page-id}/photos`` com o arquivo (``source``) e ``message``.
* Instagram (conta profissional): fluxo oficial de *content publishing* —
  ``POST /{ig-user-id}/media`` (``image_url`` + ``caption``) → aguarda ``status_code=FINISHED`` →
  ``POST /{ig-user-id}/media_publish`` (``creation_id``).
  O Instagram exige JPEG hospedado em URL pública: por isso publicamos o site antes das redes.

Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing/

Token: ``META_ACCESS_TOKEN`` (token de longa duração de Página, com ``pages_manage_posts``,
``instagram_basic`` e ``instagram_content_publish``).
"""

from __future__ import annotations

import os
import time
from typing import Any, Callable

import httpx

from ..config import MetaCfg
from ..util import ErroTransitorio, com_retentativas, http_transitorio, log
from .base import ErroPublicacao, Postagem, Publicador, ResultadoPostagem, mensagem_erro

ENV_TOKEN = "META_ACCESS_TOKEN"


class PublicadorMeta(Publicador):
    nome = "meta"

    def __init__(
        self,
        cfg: MetaCfg,
        token: str | None = None,
        http: httpx.Client | None = None,
        dormir: Callable[[float], None] = time.sleep,
        user_agent: str = "PortalNoticiasIA/1.0",
    ):
        token = token if token is not None else os.environ.get(ENV_TOKEN, "").strip()
        if not token:
            raise ErroPublicacao(f"defina {ENV_TOKEN} no ambiente ou no arquivo .env")
        if not cfg.facebook_page_id and not cfg.instagram_user_id:
            raise ErroPublicacao("configure facebook_page_id e/ou instagram_user_id em [redes.meta]")
        self.cfg = cfg
        self._token = token
        self._http_proprio = http is None
        self.http = http or httpx.Client(timeout=60, follow_redirects=True)
        self._dormir = dormir
        self.user_agent = user_agent

    def _url(self, caminho: str) -> str:
        return f"{self.cfg.graph_url.rstrip('/')}/{self.cfg.graph_versao}/{caminho.lstrip('/')}"

    def _req(self, metodo: str, caminho: str, **kwargs: Any) -> dict:
        headers = {"Authorization": f"Bearer {self._token}", "User-Agent": self.user_agent}

        def _uma() -> httpx.Response:
            r = self.http.request(metodo, self._url(caminho), headers=headers, **kwargs)
            if http_transitorio(r):
                raise ErroTransitorio(mensagem_erro(r))
            return r

        try:
            r = com_retentativas(_uma, tentativas=3, dormir=self._dormir, descricao=f"Graph API {caminho}")
        except (ErroTransitorio, httpx.HTTPError) as exc:
            raise ErroPublicacao(f"Graph API: {exc}") from exc
        if r.status_code >= 400:
            raise ErroPublicacao(f"Graph API: {mensagem_erro(r)}")
        try:
            return r.json()
        except ValueError as exc:
            raise ErroPublicacao("Graph API: resposta inválida") from exc

    # ---- Facebook -----------------------------------------------------
    def publicar_facebook(self, postagem: Postagem) -> str:
        conteudo = postagem.imagem.read_bytes()
        dados = self._req(
            "POST",
            f"{self.cfg.facebook_page_id}/photos",
            data={"message": postagem.legenda, "published": "true"},
            files={"source": (postagem.imagem.name, conteudo, "image/png")},
        )
        return str(dados.get("post_id") or dados.get("id") or "")

    # ---- Instagram ----------------------------------------------------
    def publicar_instagram(self, postagem: Postagem) -> str:
        if not postagem.imagem_url_publica.startswith("https://"):
            raise ErroPublicacao("o Instagram exige a imagem em uma URL https pública (configure [site].url e publique o site)")
        ig = self.cfg.instagram_user_id
        params = {"image_url": postagem.imagem_url_publica, "caption": postagem.legenda}
        if self.cfg.marcar_ia:
            params["is_ai_generated"] = "true"
        container = self._req("POST", f"{ig}/media", data=params).get("id")
        if not container:
            raise ErroPublicacao("Graph API não retornou o ID do contêiner de mídia")
        for n in range(self.cfg.status_tentativas):
            status = self._req("GET", str(container), params={"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise ErroPublicacao(f"contêiner do Instagram com status {status}")
            if n < self.cfg.status_tentativas - 1:
                self._dormir(self.cfg.status_intervalo_segundos)
        else:
            raise ErroPublicacao("o contêiner do Instagram não ficou pronto a tempo")
        publicado = self._req("POST", f"{ig}/media_publish", data={"creation_id": container})
        return str(publicado.get("id") or "")

    def publicar(self, postagem: Postagem) -> ResultadoPostagem:
        ids: list[str] = []
        erros: list[str] = []
        destinos: list[tuple[str, Callable[[Postagem], str]]] = []
        if self.cfg.facebook_page_id:
            destinos.append(("facebook", self.publicar_facebook))
        if self.cfg.instagram_user_id:
            destinos.append(("instagram", self.publicar_instagram))
        for nome, funcao in destinos:
            try:
                ids.append(f"{nome}:{funcao(postagem)}")
            except ErroPublicacao as exc:
                log.warning("Meta/%s: %s", nome, exc)
                erros.append(f"{nome}: {exc}")
        if erros:
            return ResultadoPostagem(False, "; ".join(erros), ids)
        return ResultadoPostagem(True, "publicado em " + ", ".join(n for n, _ in destinos), ids)
