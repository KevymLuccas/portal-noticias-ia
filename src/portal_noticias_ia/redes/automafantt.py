"""Publicação automática com o AutomaFantt (https://automafantt.com.br).

Você conecta suas redes no AutomaFantt, gera uma chave de API e o portal posta cada matéria
nas contas escolhidas. Contrato REST usado (``Authorization: Bearer <AUTOMAFANTT_API_KEY>``):

* ``GET  /verify``            → dados da conta/plano (``canPublish`` opcional)
* ``GET  /accounts``          → ``{"accounts": [...]}``
* ``POST /media/upload-url``  → ``{"mediaId", "uploadUrl"}``; em seguida ``PUT`` dos bytes em ``uploadUrl``
* ``POST /posts``             → HTTP 201 ``{"ok": true, "posts": [...]}``
"""

from __future__ import annotations

import mimetypes
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from ..config import AutomaFanttCfg
from ..util import ErroTransitorio, com_retentativas, http_transitorio, log
from .base import ErroPublicacao, Postagem, Publicador, ResultadoPostagem, mensagem_erro

ENV_CHAVE = "AUTOMAFANTT_API_KEY"


class ErroAutomaFantt(ErroPublicacao):
    def __init__(self, mensagem: str, status: int | None = None):
        super().__init__(mensagem)
        self.status = status


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ClienteAutomaFantt:
    def __init__(
        self,
        chave: str | None = None,
        base_url: str = "https://automafantt.com.br/api/v1",
        http: httpx.Client | None = None,
        timeout: float = 60.0,
        user_agent: str = "PortalNoticiasIA/1.0",
        tentativas: int = 3,
        dormir=None,
    ):
        chave = chave if chave is not None else os.environ.get(ENV_CHAVE, "").strip()
        if not chave:
            raise ErroAutomaFantt(f"defina {ENV_CHAVE} no ambiente ou no arquivo .env")
        self.base_url = base_url.rstrip("/")
        self._chave = chave
        self._http_proprio = http is None
        self.http = http or httpx.Client(timeout=timeout, follow_redirects=True)
        self.user_agent = user_agent
        self.tentativas = tentativas
        self._dormir = dormir

    def fechar(self) -> None:
        if self._http_proprio:
            self.http.close()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._chave}", "User-Agent": self.user_agent, "Accept": "application/json"}

    def _req(self, metodo: str, caminho: str, **kwargs: Any) -> httpx.Response:
        url = f"{self.base_url}/{caminho.lstrip('/')}"

        def _uma() -> httpx.Response:
            r = self.http.request(metodo, url, headers=self._headers(), **kwargs)
            if http_transitorio(r):
                raise ErroTransitorio(mensagem_erro(r))
            return r

        extra = {"dormir": self._dormir} if self._dormir else {}
        try:
            return com_retentativas(_uma, tentativas=self.tentativas, descricao=f"AutomaFantt {metodo} /{caminho}", **extra)
        except ErroTransitorio as exc:
            raise ErroAutomaFantt(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise ErroAutomaFantt(f"falha de rede: {exc}") from exc

    @staticmethod
    def _checar(r: httpx.Response, esperado: tuple[int, ...] = (200,)) -> Any:
        if r.status_code not in esperado:
            if r.status_code == 401:
                raise ErroAutomaFantt(f"{mensagem_erro(r)} — confira a AUTOMAFANTT_API_KEY", 401)
            raise ErroAutomaFantt(mensagem_erro(r), r.status_code)
        try:
            return r.json()
        except ValueError as exc:
            raise ErroAutomaFantt(f"resposta inválida (HTTP {r.status_code})", r.status_code) from exc

    # ---- endpoints ----------------------------------------------------
    def verificar(self) -> dict:
        dados = self._checar(self._req("GET", "verify"))
        return dados if isinstance(dados, dict) else {}

    def contas(self) -> list[dict]:
        dados = self._checar(self._req("GET", "accounts"))
        contas = dados.get("accounts", []) if isinstance(dados, dict) else []
        return [c for c in contas if isinstance(c, dict)]

    def enviar_midia(self, arquivo: Path, content_type: str | None = None) -> str:
        arquivo = Path(arquivo)
        conteudo = arquivo.read_bytes()
        tipo = content_type or mimetypes.guess_type(arquivo.name)[0] or "application/octet-stream"
        dados = self._checar(
            self._req("POST", "media/upload-url", json={"filename": arquivo.name, "contentType": tipo, "size": len(conteudo)}),
            (200, 201),
        )
        media_id, upload_url = dados.get("mediaId"), dados.get("uploadUrl")
        if not media_id or not upload_url:
            raise ErroAutomaFantt("resposta de upload sem mediaId/uploadUrl")
        # A URL de upload é pré-assinada: NÃO enviamos a chave de API para ela.
        try:
            r = self.http.put(upload_url, content=conteudo, headers={"Content-Type": tipo})
        except httpx.HTTPError as exc:
            raise ErroAutomaFantt(f"falha no upload da mídia: {exc}") from exc
        if r.status_code not in (200, 201):
            raise ErroAutomaFantt(f"upload da mídia recusado (HTTP {r.status_code})", r.status_code)
        return str(media_id)

    def criar_post(
        self,
        media_id: str,
        account_ids: list[str],
        caption: str | None = None,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        scheduled_at: datetime | None = None,
        tipo: str = "normal",
    ) -> dict:
        corpo: dict[str, Any] = {"mediaId": media_id, "accountIds": list(account_ids), "type": tipo}
        if caption:
            corpo["caption"] = caption
        if title:
            corpo["title"] = title
        if description:
            corpo["description"] = description
        if tags:
            corpo["tags"] = list(tags)
        if scheduled_at:
            corpo["scheduledAt"] = _iso(scheduled_at)
        r = self._req("POST", "posts", json=corpo)
        dados = self._checar(r, (201,))
        if not isinstance(dados, dict) or not dados.get("ok"):
            erro = dados.get("error") if isinstance(dados, dict) else None
            raise ErroAutomaFantt(str(erro or "o AutomaFantt não confirmou a postagem"), r.status_code)
        return dados


def nome_conta(conta: dict) -> str:
    for chave in ("name", "username", "displayName", "handle", "title"):
        if conta.get(chave):
            return str(conta[chave])
    return "(sem nome)"


def rede_conta(conta: dict) -> str:
    for chave in ("platform", "network", "provider", "type"):
        if conta.get(chave):
            return str(conta[chave])
    return "?"


class PublicadorAutomaFantt(Publicador):
    nome = "automafantt"

    def __init__(self, cfg: AutomaFanttCfg, cliente: ClienteAutomaFantt | None = None, user_agent: str = "PortalNoticiasIA/1.0"):
        self.cfg = cfg
        self.cliente = cliente or ClienteAutomaFantt(base_url=cfg.base_url, user_agent=user_agent)
        self._verificado: dict | None = None

    def fechar(self) -> None:
        self.cliente.fechar()

    def pode_publicar(self) -> tuple[bool, str]:
        if self._verificado is None:
            self._verificado = self.cliente.verificar()
        if self._verificado.get("canPublish") is False:
            motivo = self._verificado.get("reason") or self._verificado.get("message") or "plano/conta sem permissão de publicar"
            return False, f"AutomaFantt informou canPublish=false ({motivo}); publicação ignorada"
        return True, ""

    def publicar(self, postagem: Postagem) -> ResultadoPostagem:
        if not self.cfg.account_ids:
            motivo = "configure [redes.automafantt].account_ids (rode 'portal-ia contas'); publicação ignorada"
            log.warning(motivo)
            return ResultadoPostagem(False, motivo, pulado=True)
        ok, motivo = self.pode_publicar()
        if not ok:
            log.warning(motivo)
            return ResultadoPostagem(False, motivo, pulado=True)
        media_id = self.cliente.enviar_midia(postagem.imagem, "image/png")
        dados = self.cliente.criar_post(
            media_id,
            self.cfg.account_ids,
            caption=postagem.legenda,
            title=postagem.titulo if self.cfg.enviar_titulo else None,
            description=postagem.descricao if self.cfg.enviar_titulo else None,
            tags=postagem.tags if self.cfg.enviar_tags else None,
            scheduled_at=postagem.agendar_para,
            tipo=self.cfg.tipo,
        )
        ids = [str(p.get("id")) for p in dados.get("posts", []) if isinstance(p, dict) and p.get("id")]
        quando = f" agendado para {_iso(postagem.agendar_para)}" if postagem.agendar_para else ""
        return ResultadoPostagem(True, f"{len(dados.get('posts', []))} post(s) criados{quando}", ids)
