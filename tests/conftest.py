"""Fixtures compartilhadas. Nenhum teste deste diretório acessa a rede (exceto os marcados com ``rede``)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from portal_noticias_ia.config import Config
from portal_noticias_ia.ia.base import ProvedorIA, RespostaIA
from portal_noticias_ia.modelos_dados import Artigo, ItemFeed

RAIZ = Path(__file__).resolve().parents[1]
FEEDS = RAIZ / "examples" / "feeds"
AGORA = datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc)

VARIAVEIS_SENSIVEIS = [
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MUSE_API_KEY", "MODEL_API_KEY",
    "AUTOMAFANTT_API_KEY", "META_ACCESS_TOKEN", "WEBHOOK_TOKEN", "FTP_SENHA", "PORTAL_IA_CONFIG",
]


@pytest.fixture(autouse=True)
def ambiente_limpo(monkeypatch):
    """Nenhuma chave real do ambiente vaza para os testes."""
    for nome in VARIAVEIS_SENSIVEIS:
        monkeypatch.delenv(nome, raising=False)


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    """Backoff instantâneo: as retentativas não deixam a suíte lenta."""
    monkeypatch.setattr("portal_noticias_ia.util.time.sleep", lambda s: None)


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch, request):
    """Qualquer tentativa de criar um cliente HTTP real falha (salvo testes marcados com ``rede``)."""
    if request.node.get_closest_marker("rede"):
        return
    original = httpx.Client.__init__

    def init(self, *args, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = httpx.MockTransport(
                lambda req: (_ for _ in ()).throw(RuntimeError(f"acesso à rede bloqueado nos testes: {req.url}"))
            )
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "__init__", init)


def config_dados(**extra) -> dict:
    dados = {
        "site": {"nome": "Portal Teste", "url": "https://noticias.exemplo.com.br/", "saida": "public", "dados": "data"},
        "ia": {"provedor": "demo"},
        "redacao": {"artigos_por_execucao": 18, "buscar_texto_completo": False},
        "limites": {"artigos_por_dia": 100},
        "coleta": {"idade_maxima_horas": 0},
        "categorias": [
            {"nome": "Tecnologia", "cor": "#2563eb", "feeds": [{"url": str(FEEDS / "tecnologia.xml"), "nome": "Tecnologia Exemplo"}]},
            {"nome": "Economia", "cor": "#059669", "feeds": [{"url": str(FEEDS / "economia.xml"), "nome": "Economia Exemplo"}]},
            {"nome": "Ciência", "cor": "#7c3aed", "feeds": [{"url": str(FEEDS / "ciencia.xml"), "nome": "Ciência Exemplo"}]},
        ],
    }
    for secao, valores in extra.items():
        if isinstance(valores, dict) and isinstance(dados.get(secao), dict):
            dados[secao].update(valores)
        else:
            dados[secao] = valores
    return dados


@pytest.fixture
def fazer_cfg(tmp_path):
    def _fazer(**extra) -> Config:
        cfg = Config.model_validate(config_dados(**extra))
        cfg.base_dir = tmp_path
        return cfg

    return _fazer


@pytest.fixture
def cfg(fazer_cfg) -> Config:
    return fazer_cfg()


@pytest.fixture
def item() -> ItemFeed:
    return ItemFeed(
        id=1,
        url="https://fonte.example.com/noticia-1",
        url_norm="https://fonte.example.com/noticia-1",
        titulo="Startup brasileira lança assistente de voz que funciona sem internet",
        resumo=(
            "A empresa paulista apresentou nesta sexta-feira um assistente de voz capaz de responder perguntas "
            "simples sem conexão com a internet, rodando direto em celulares de entrada. O produto chega primeiro "
            "a cidades do interior onde o sinal de dados ainda é instável e deve custar menos que um plano mensal."
        ),
        categoria="tecnologia",
        fonte="Tecnologia Exemplo",
        publicado_em=AGORA,
    )


def saida_valida(**mudancas) -> dict:
    dados = {
        "titulo": "Assistente de voz brasileiro passa a funcionar mesmo sem conexão",
        "subtitulo": "Ferramenta foi pensada para aparelhos de entrada e regiões com sinal fraco.",
        "corpo_markdown": "\n\n".join([
            "Uma empresa de São Paulo revelou um assistente de voz que dispensa acesso à rede para tarefas básicas, "
            "segundo a Tecnologia Exemplo.",
            "A proposta é atender quem usa aparelhos mais baratos e vive em lugares onde a cobertura móvel ainda "
            "falha com frequência.",
            "Os detalhes sobre preço final e data de chegada às lojas não foram divulgados até o momento.",
        ]),
        "tags": ["tecnologia", "assistente de voz", "#Conectividade"],
        "categoria": "Tecnologia",
        "legenda_social": "Assistente de voz brasileiro funciona até sem internet. #Tecnologia #IA",
    }
    dados.update(mudancas)
    return dados


class ProvedorFalso(ProvedorIA):
    """Provedor de IA de mentira: devolve respostas pré-programadas e registra as chamadas."""

    nome = "falso"

    def __init__(self, respostas: list, modelo: str = "falso-1"):
        super().__init__(modelo)
        self.respostas = list(respostas)
        self.chamadas: list[tuple[str, str]] = []

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        self.chamadas.append((sistema, usuario))
        r = self.respostas.pop(0) if len(self.respostas) > 1 else self.respostas[0]
        if isinstance(r, Exception):
            raise r
        texto = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
        return RespostaIA(texto, 1000, 500)


def artigo_exemplo(**mudancas) -> Artigo:
    dados = dict(
        slug="assistente-de-voz",
        titulo="Assistente de voz brasileiro passa a funcionar mesmo sem conexão",
        subtitulo="Ferramenta foi pensada para aparelhos de entrada.",
        corpo_md="Parágrafo um.\n\nParágrafo dois.\n\nParágrafo três.",
        tags=["Tecnologia", "IA"],
        categoria="tecnologia",
        legenda="Assistente de voz funciona sem internet. #Tecnologia",
        fonte_nome="Tecnologia Exemplo",
        fonte_url="https://fonte.example.com/noticia-1",
        criado_em=AGORA,
        provedor="demo",
        modelo="demo-1",
    )
    dados.update(mudancas)
    return Artigo(**dados)
