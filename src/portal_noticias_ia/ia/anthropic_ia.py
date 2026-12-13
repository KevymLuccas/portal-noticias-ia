"""Provedor Claude (Anthropic) via SDK oficial ``anthropic`` (Messages API)."""

from __future__ import annotations

from typing import Any

from .base import ErroIA, ProvedorIA, RespostaIA, estimar_tokens, importar_sdk


class ProvedorAnthropic(ProvedorIA):
    nome = "anthropic"

    def __init__(
        self,
        modelo: str,
        chave: str | None = None,
        temperatura: float = 0.6,
        max_tokens: int = 1800,
        base_url: str | None = None,
        timeout: float = 90.0,
        cliente: Any = None,
    ):
        super().__init__(modelo, temperatura, max_tokens)
        if cliente is None:
            if not chave:
                raise ErroIA("defina ANTHROPIC_API_KEY no ambiente ou no arquivo .env")
            sdk = importar_sdk("anthropic", "anthropic")
            kwargs: dict[str, Any] = {"api_key": chave, "timeout": timeout, "max_retries": 2}
            if base_url:
                kwargs["base_url"] = base_url
            cliente = sdk.Anthropic(**kwargs)
        self.cliente = cliente

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        resp = self.cliente.messages.create(
            model=self.modelo,
            max_tokens=self.max_tokens,
            system=sistema,
            messages=[{"role": "user", "content": usuario}],
        )
        partes = [getattr(b, "text", "") for b in getattr(resp, "content", []) if getattr(b, "type", "text") == "text"]
        texto = "".join(partes).strip()
        if not texto:
            raise ErroIA("o Claude retornou uma resposta vazia")
        uso = getattr(resp, "usage", None)
        entrada = getattr(uso, "input_tokens", None) or estimar_tokens(sistema + usuario)
        saida = getattr(uso, "output_tokens", None) or estimar_tokens(texto)
        return RespostaIA(texto, int(entrada), int(saida))
