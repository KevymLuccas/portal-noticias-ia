"""Interface comum dos publicadores de redes sociais."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

from ..modelos_dados import Artigo


class ErroPublicacao(Exception):
    """Falha ao publicar em uma rede social."""


@dataclass
class Postagem:
    """O que será publicado: imagem 1080x1350 + legenda com link da matéria."""

    artigo: Artigo
    legenda: str
    link: str
    imagem: Path  # PNG 1080x1350
    imagem_jpg: Path | None = None  # JPEG 1080x1350 (Instagram só aceita JPEG)
    imagem_url_publica: str = ""  # URL pública do JPEG, exigida pela Graph API do Instagram
    agendar_para: datetime | None = None

    @property
    def titulo(self) -> str:
        return self.artigo.titulo

    @property
    def descricao(self) -> str:
        return self.artigo.subtitulo

    @property
    def tags(self) -> list[str]:
        return self.artigo.tags


@dataclass
class ResultadoPostagem:
    ok: bool
    detalhe: str = ""
    ids: list[str] = field(default_factory=list)
    pulado: bool = False  # não é erro: por exemplo, conta sem permissão de publicar


class Publicador:
    nome = "base"

    def publicar(self, postagem: Postagem) -> ResultadoPostagem:  # pragma: no cover - abstrato
        raise NotImplementedError

    def fechar(self) -> None:
        cliente = getattr(self, "http", None)
        if isinstance(cliente, httpx.Client) and getattr(self, "_http_proprio", False):
            cliente.close()


def mensagem_erro(resposta: httpx.Response) -> str:
    """Extrai a mensagem de erro de respostas JSON comuns (``error``, ``error.message``, ``message``)."""
    try:
        dados = resposta.json()
    except ValueError:
        return f"HTTP {resposta.status_code}: {resposta.text[:200]}"
    if isinstance(dados, dict):
        erro = dados.get("error")
        if isinstance(erro, dict):
            erro = erro.get("message") or erro.get("error_user_msg") or str(erro)
        msg = erro or dados.get("message") or dados.get("detail")
        if msg:
            return f"HTTP {resposta.status_code}: {msg}"
    return f"HTTP {resposta.status_code}"
