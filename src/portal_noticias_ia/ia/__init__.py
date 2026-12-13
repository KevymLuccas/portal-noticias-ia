"""Provedores de IA plugáveis: ``demo``, ``gemini``, ``openai``, ``anthropic`` e ``muse``."""

from __future__ import annotations

from ..config import Config, chave_api
from .base import ErroDependencia, ErroIA, ProvedorIA, RespostaIA
from .demo import ProvedorDemo


def criar_provedor(cfg: Config, simular: bool = False) -> ProvedorIA:
    """Instancia o provedor configurado. Em ``--simular`` usamos sempre o ``demo`` (sem custo)."""
    ia = cfg.ia
    if simular or ia.provedor == "demo":
        return ProvedorDemo(ia.modelo_efetivo("demo"))
    kwargs = dict(
        modelo=ia.modelo_efetivo(),
        chave=chave_api(ia.provedor),
        temperatura=ia.temperatura,
        max_tokens=ia.max_tokens_saida,
        base_url=ia.base_url or None,
        timeout=ia.timeout_segundos,
    )
    if ia.provedor == "openai":
        from .openai_ia import ProvedorOpenAI

        return ProvedorOpenAI(**kwargs)
    if ia.provedor == "muse":
        from .openai_ia import ProvedorMuse

        return ProvedorMuse(**kwargs)
    if ia.provedor == "anthropic":
        from .anthropic_ia import ProvedorAnthropic

        return ProvedorAnthropic(**kwargs)
    if ia.provedor == "gemini":
        from .gemini_ia import ProvedorGemini

        return ProvedorGemini(**kwargs)
    raise ErroIA(f"provedor desconhecido: {ia.provedor}")  # pragma: no cover


__all__ = ["criar_provedor", "ProvedorIA", "RespostaIA", "ErroIA", "ErroDependencia", "ProvedorDemo"]
