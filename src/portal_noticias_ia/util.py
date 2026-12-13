"""Retentativas com backoff, logging sem segredos e relógio."""

from __future__ import annotations

import logging
import os
import random
import re
import time
from datetime import date, datetime, timezone
from typing import Callable, TypeVar
from zoneinfo import ZoneInfo

import httpx

T = TypeVar("T")

log = logging.getLogger("portal_ia")

_NOME_SEGREDO = re.compile(r"(KEY|TOKEN|SECRET|SENHA|PASSWORD)$", re.IGNORECASE)


class ErroTransitorio(Exception):
    """Erro que vale a pena tentar de novo (rede, 429, 5xx)."""


def com_retentativas(
    funcao: Callable[[], T],
    *,
    tentativas: int = 3,
    base: float = 1.0,
    maximo: float = 30.0,
    excecoes: tuple[type[BaseException], ...] = (ErroTransitorio, httpx.TransportError),
    dormir: Callable[[float], None] | None = None,
    descricao: str = "operação",
) -> T:
    """Executa ``funcao`` com backoff exponencial (com jitter) para erros transitórios."""
    dormir = dormir or time.sleep
    for n in range(1, tentativas + 1):
        try:
            return funcao()
        except excecoes as exc:
            if n >= tentativas:
                raise
            espera = min(maximo, base * (2 ** (n - 1))) * (0.8 + random.random() * 0.4)
            log.warning("%s falhou (%s); nova tentativa %d/%d em %.1fs", descricao, exc, n + 1, tentativas, espera)
            dormir(espera)
    raise RuntimeError("inalcançável")  # pragma: no cover


def http_transitorio(resposta: httpx.Response) -> bool:
    return resposta.status_code == 429 or resposta.status_code >= 500


def segredos_do_ambiente() -> list[str]:
    return [v for k, v in os.environ.items() if _NOME_SEGREDO.search(k) and v and len(v) >= 6]


def mascarar(texto: str, segredos: list[str] | None = None) -> str:
    for s in segredos if segredos is not None else segredos_do_ambiente():
        texto = texto.replace(s, "***")
    texto = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", r"\1***", texto)
    texto = re.sub(r"(access_token=)[^&\s]+", r"\1***", texto)
    return texto


class FiltroSegredos(logging.Filter):
    """Garante que nenhuma chave de API apareça nos logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover
            return True
        record.msg = mascarar(msg)
        record.args = None
        return True


def configurar_log(verbose: bool = False) -> None:
    raiz = logging.getLogger("portal_ia")
    if any(isinstance(f, FiltroSegredos) for h in raiz.handlers for f in h.filters):
        raiz.setLevel(logging.DEBUG if verbose else logging.INFO)
        return
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    h.addFilter(FiltroSegredos())
    raiz.addHandler(h)
    raiz.setLevel(logging.DEBUG if verbose else logging.INFO)
    raiz.propagate = False
    # Bibliotecas HTTP podem logar URLs com tokens; mantemos em WARNING.
    for nome in ("httpx", "httpcore", "openai", "anthropic", "google_genai"):
        logging.getLogger(nome).setLevel(logging.WARNING)


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def fuso(nome: str) -> ZoneInfo:
    try:
        return ZoneInfo(nome)
    except Exception:  # pragma: no cover - fuso inválido
        return ZoneInfo("UTC")


def dia_local(momento: datetime, nome_fuso: str) -> date:
    return momento.astimezone(fuso(nome_fuso)).date()
