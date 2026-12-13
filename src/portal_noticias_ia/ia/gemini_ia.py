"""Provedor Gemini (Google) via SDK oficial ``google-genai``.

As versões atuais do SDK expõem a *Interactions API* (``client.interactions.create``), que é o
caminho mostrado na documentação do Google AI Studio. Versões anteriores do SDK só têm
``client.models.generate_content``; usamos essa como alternativa automática.
"""

from __future__ import annotations

from typing import Any

from .base import ErroIA, ProvedorIA, RespostaIA, estimar_tokens, importar_sdk


def _primeiro_int(obj: Any, nomes: tuple[str, ...]) -> int | None:
    for nome in nomes:
        valor = getattr(obj, nome, None)
        if isinstance(valor, int) and valor > 0:
            return valor
    return None


class ProvedorGemini(ProvedorIA):
    nome = "gemini"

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
                raise ErroIA("defina GEMINI_API_KEY no ambiente ou no arquivo .env")
            genai = importar_sdk("google.genai", "gemini")
            cliente = genai.Client(api_key=chave)
        self.cliente = cliente

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        if hasattr(self.cliente, "interactions"):
            resp = self.cliente.interactions.create(
                model=self.modelo,
                input=usuario,
                system_instruction=sistema,
                response_format={"type": "text", "mime_type": "application/json"},
            )
            texto = getattr(resp, "output_text", "") or ""
        else:
            resp = self.cliente.models.generate_content(
                model=self.modelo,
                contents=usuario,
                config={
                    "system_instruction": sistema,
                    "temperature": self.temperatura,
                    "max_output_tokens": self.max_tokens,
                    "response_mime_type": "application/json",
                },
            )
            texto = getattr(resp, "text", "") or ""
        if not texto:
            raise ErroIA("o Gemini retornou uma resposta vazia")
        uso = getattr(resp, "usage", None) or getattr(resp, "usage_metadata", None)
        entrada = _primeiro_int(uso, ("total_input_tokens", "input_tokens", "prompt_token_count"))
        saida = _primeiro_int(uso, ("total_output_tokens", "output_tokens", "candidates_token_count"))
        return RespostaIA(
            texto,
            entrada or estimar_tokens(sistema + usuario),
            saida or estimar_tokens(texto),
        )
