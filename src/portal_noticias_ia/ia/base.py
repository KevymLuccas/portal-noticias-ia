"""Interface comum dos provedores de IA."""

from __future__ import annotations

from dataclasses import dataclass


class ErroIA(Exception):
    """Falha ao gerar texto com o provedor de IA."""


class ErroDependencia(ErroIA):
    """SDK do provedor não instalado."""


@dataclass
class RespostaIA:
    texto: str
    tokens_entrada: int = 0
    tokens_saida: int = 0


class ProvedorIA:
    """Classe base. Subclasses implementam :meth:`gerar`."""

    nome = "base"
    pago = True

    def __init__(self, modelo: str, temperatura: float = 0.6, max_tokens: int = 1800):
        self.modelo = modelo
        self.temperatura = temperatura
        self.max_tokens = max_tokens

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:  # pragma: no cover - abstrato
        raise NotImplementedError


def estimar_tokens(texto: str) -> int:
    """Estimativa grosseira (≈4 caracteres por token) quando o provedor não informa o uso."""
    return max(1, len(texto) // 4)


def importar_sdk(modulo: str, extra: str):
    import importlib

    try:
        return importlib.import_module(modulo)
    except ImportError as exc:
        raise ErroDependencia(
            f"o SDK '{modulo}' não está instalado. Instale com: pip install \"portal-noticias-ia[{extra}]\""
        ) from exc
