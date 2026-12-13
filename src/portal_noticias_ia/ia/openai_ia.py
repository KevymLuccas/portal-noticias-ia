"""Provedores compatíveis com o SDK oficial da OpenAI: ChatGPT (OpenAI) e Muse (Meta).

* ``openai`` usa a **Responses API** (``client.responses.create``).
* ``muse`` usa a **Meta Model API** (``https://api.meta.ai/v1``), que é compatível com o SDK
  da OpenAI. Seguindo o exemplo oficial da Meta, usamos ``chat.completions.create``.
  Documentação: https://dev.meta.ai/docs/protocols/chat-completions
"""

from __future__ import annotations

from typing import Any

from .base import ErroIA, ProvedorIA, RespostaIA, estimar_tokens, importar_sdk

MUSE_BASE_URL = "https://api.meta.ai/v1"


class ProvedorOpenAI(ProvedorIA):
    nome = "openai"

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
                raise ErroIA("defina OPENAI_API_KEY no ambiente ou no arquivo .env")
            sdk = importar_sdk("openai", "openai")
            cliente = sdk.OpenAI(api_key=chave, base_url=base_url or None, timeout=timeout, max_retries=2)
        self.cliente = cliente

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        resp = self.cliente.responses.create(
            model=self.modelo,
            instructions=sistema,
            input=usuario,
            max_output_tokens=self.max_tokens,
        )
        texto = getattr(resp, "output_text", "") or ""
        if not texto:
            raise ErroIA("a OpenAI retornou uma resposta vazia")
        uso = getattr(resp, "usage", None)
        entrada = getattr(uso, "input_tokens", None) or estimar_tokens(sistema + usuario)
        saida = getattr(uso, "output_tokens", None) or estimar_tokens(texto)
        return RespostaIA(texto, int(entrada), int(saida))


class ProvedorMuse(ProvedorIA):
    nome = "muse"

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
                raise ErroIA("defina MUSE_API_KEY (chave da Meta Model API, criada em dev.meta.ai) no .env")
            sdk = importar_sdk("openai", "muse")
            cliente = sdk.OpenAI(api_key=chave, base_url=base_url or MUSE_BASE_URL, timeout=timeout, max_retries=2)
        self.cliente = cliente

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        resp = self.cliente.chat.completions.create(
            model=self.modelo,
            messages=[
                {"role": "system", "content": sistema},
                {"role": "user", "content": usuario},
            ],
            temperature=self.temperatura,
            max_completion_tokens=self.max_tokens,
        )
        try:
            texto = resp.choices[0].message.content or ""
        except (AttributeError, IndexError) as exc:
            raise ErroIA("resposta inesperada da Meta Model API") from exc
        if not texto:
            raise ErroIA("a Meta Model API retornou uma resposta vazia")
        uso = getattr(resp, "usage", None)
        entrada = getattr(uso, "prompt_tokens", None) or estimar_tokens(sistema + usuario)
        saida = getattr(uso, "completion_tokens", None) or estimar_tokens(texto)
        return RespostaIA(texto, int(entrada), int(saida))
