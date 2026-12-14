"""Leitura e validação do ``config.toml``.

As chaves de API **nunca** ficam no arquivo de configuração: elas vêm do ambiente
(ou de um arquivo ``.env`` ao lado do config).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import USER_AGENT_PADRAO
from .texto import slugify

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python 3.10
    import tomli as tomllib


class ErroConfig(Exception):
    """Configuração ausente ou inválida."""


PROVEDORES = ("demo", "gemini", "openai", "anthropic", "muse")
REDES = ("automafantt", "meta", "webhook")

MODELOS_PADRAO: dict[str, str] = {
    "demo": "demo-1",
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-6.2-sol",
    "anthropic": "claude-sonnet-5-5",
    "muse": "muse-spark-1.3",
}

# Variáveis de ambiente com a chave de cada provedor (a primeira encontrada vence).
ENV_CHAVES: dict[str, tuple[str, ...]] = {
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "muse": ("MUSE_API_KEY", "MODEL_API_KEY"),
}


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Feed(_Base):
    url: str
    nome: str = ""


class Categoria(_Base):
    nome: str
    slug: str = ""
    cor: str = "#1f4e79"
    descricao: str = ""
    feeds: list[Feed] = Field(default_factory=list)

    @field_validator("feeds", mode="before")
    @classmethod
    def _feeds_texto(cls, valor: Any) -> Any:
        if isinstance(valor, list):
            return [{"url": f} if isinstance(f, str) else f for f in valor]
        return valor

    @model_validator(mode="after")
    def _slug(self) -> "Categoria":
        if not self.slug:
            self.slug = slugify(self.nome)
        return self


class SiteCfg(_Base):
    nome: str = "Gazeta Austral"
    slogan: str = "Notícias do dia, redigidas com auxílio de IA e sempre com a fonte"
    descricao: str = "Portal de notícias automatizado: fontes citadas, texto original e rótulo de IA em cada matéria."
    url: str = "https://exemplo.com.br"
    idioma: str = "pt-BR"
    fuso: str = "America/Sao_Paulo"
    saida: str = "public"
    dados: str = "data"
    itens_por_pagina: int = Field(24, ge=4, le=200)
    cor_destaque: str = "#9f1d20"
    autor: str = "Redação IA"
    fonte_ttf: str = ""
    politica_url: str = ""

    @field_validator("url")
    @classmethod
    def _url(cls, valor: str) -> str:
        return valor.rstrip("/")


class IACfg(_Base):
    provedor: Literal["demo", "gemini", "openai", "anthropic", "muse"] = "demo"
    modelo: str = ""
    temperatura: float = Field(0.6, ge=0, le=2)
    max_tokens_saida: int = Field(1800, ge=256, le=32000)
    preco_entrada_por_milhao: float = Field(0.0, ge=0)
    preco_saida_por_milhao: float = Field(0.0, ge=0)
    base_url: str = ""
    timeout_segundos: float = 90.0
    modelos: dict[str, str] = Field(default_factory=dict)

    def modelo_efetivo(self, provedor: str | None = None) -> str:
        prov = provedor or self.provedor
        if prov == self.provedor and self.modelo:
            return self.modelo
        return self.modelos.get(prov) or MODELOS_PADRAO[prov]


class RedacaoCfg(_Base):
    artigos_por_execucao: int = Field(5, ge=0, le=200)
    max_palavras_copiadas: int = Field(25, ge=5, le=200)
    buscar_texto_completo: bool = True
    max_caracteres_fonte: int = Field(6000, ge=500)
    tentativas: int = Field(2, ge=1, le=5)
    min_paragrafos: int = Field(3, ge=1)
    max_paragrafos: int = Field(6, ge=1)


class LimitesCfg(_Base):
    artigos_por_dia: int = Field(30, ge=0)
    tokens_por_dia: int = Field(300_000, ge=0)
    custo_maximo_dia_usd: float = Field(3.0, ge=0)


class ColetaCfg(_Base):
    max_itens_por_feed: int = Field(15, ge=1)
    idade_maxima_horas: float = Field(48, ge=0)
    similaridade_titulo: float = Field(0.82, gt=0, le=1)
    timeout_segundos: float = Field(20, gt=0)
    user_agent: str = USER_AGENT_PADRAO
    respeitar_robots: bool = True


class AutomaFanttCfg(_Base):
    base_url: str = "https://automafantt.com.br/api/v1"
    account_ids: list[str] = Field(default_factory=list)
    tipo: str = "normal"
    enviar_titulo: bool = True
    enviar_tags: bool = True


class MetaCfg(_Base):
    graph_versao: str = "v26.0"
    graph_url: str = "https://graph.facebook.com"
    facebook_page_id: str = ""
    instagram_user_id: str = ""
    marcar_ia: bool = True
    status_tentativas: int = Field(5, ge=1)
    status_intervalo_segundos: float = Field(10, ge=0)


class WebhookCfg(_Base):
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)


class RedesCfg(_Base):
    ativas: list[str] = Field(default_factory=list)
    espacamento_minutos: int = Field(0, ge=0)
    incluir_link: bool = True
    max_por_execucao: int = Field(10, ge=0)
    automafantt: AutomaFanttCfg = Field(default_factory=AutomaFanttCfg)
    meta: MetaCfg = Field(default_factory=MetaCfg)
    webhook: WebhookCfg = Field(default_factory=WebhookCfg)

    @field_validator("ativas")
    @classmethod
    def _redes(cls, valor: list[str]) -> list[str]:
        for rede in valor:
            if rede not in REDES:
                raise ValueError(f"rede desconhecida: {rede!r} (use {', '.join(REDES)})")
        return valor


class PublicacaoCfg(_Base):
    destino: Literal["", "pasta", "rsync", "ftp"] = ""
    pasta: str = ""
    rsync_destino: str = ""
    rsync_opcoes: list[str] = Field(default_factory=lambda: ["-az", "--delete"])
    ftp_host: str = ""
    ftp_usuario: str = ""
    ftp_diretorio: str = "/"
    ftp_tls: bool = True


class Config(_Base):
    site: SiteCfg = Field(default_factory=SiteCfg)
    ia: IACfg = Field(default_factory=IACfg)
    redacao: RedacaoCfg = Field(default_factory=RedacaoCfg)
    limites: LimitesCfg = Field(default_factory=LimitesCfg)
    coleta: ColetaCfg = Field(default_factory=ColetaCfg)
    categorias: list[Categoria] = Field(default_factory=list)
    redes: RedesCfg = Field(default_factory=RedesCfg)
    publicacao: PublicacaoCfg = Field(default_factory=PublicacaoCfg)

    # Preenchido pelo carregador (não vem do TOML).
    base_dir: Path = Field(default_factory=Path.cwd, exclude=True)

    @model_validator(mode="after")
    def _categorias_unicas(self) -> "Config":
        slugs = [c.slug for c in self.categorias]
        if len(slugs) != len(set(slugs)):
            raise ValueError("há categorias com o mesmo slug")
        return self

    # ---- caminhos -----------------------------------------------------
    def caminho(self, valor: str | os.PathLike[str]) -> Path:
        p = Path(valor)
        return p if p.is_absolute() else (self.base_dir / p)

    @property
    def dir_saida(self) -> Path:
        return self.caminho(self.site.saida)

    @property
    def dir_dados(self) -> Path:
        return self.caminho(self.site.dados)

    @property
    def arquivo_banco(self) -> Path:
        return self.dir_dados / "portal.sqlite"

    @property
    def dir_midia(self) -> Path:
        return self.dir_dados / "midia"

    def categoria(self, nome_ou_slug: str) -> Categoria | None:
        alvo = slugify(nome_ou_slug)
        for cat in self.categorias:
            if cat.slug == alvo or slugify(cat.nome) == alvo:
                return cat
        return None

    def modo_simulacao(self) -> "Config":
        """Cópia da config que grava estado e site numa área separada (``data/simulacao``)."""
        copia = self.model_copy(deep=True)
        copia.base_dir = self.base_dir
        base = self.dir_dados / "simulacao"
        copia.site.dados = str(base)
        copia.site.saida = str(base / "public")
        copia.publicacao.destino = ""
        return copia


def carregar_config(caminho: str | os.PathLike[str] = "config.toml", carregar_env: bool = True) -> Config:
    arquivo = Path(caminho)
    if not arquivo.exists():
        raise ErroConfig(
            f"arquivo de configuração não encontrado: {arquivo}. Rode 'portal-ia iniciar' para criar um."
        )
    try:
        dados = tomllib.loads(arquivo.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ErroConfig(f"{arquivo}: TOML inválido: {exc}") from exc
    try:
        cfg = Config.model_validate(dados)
    except Exception as exc:  # pydantic.ValidationError
        raise ErroConfig(f"{arquivo}: configuração inválida:\n{exc}") from exc
    cfg.base_dir = arquivo.resolve().parent
    if carregar_env:
        carregar_dotenv(cfg.base_dir / ".env")
    return cfg


def carregar_dotenv(arquivo: Path) -> None:
    if arquivo.exists():
        from dotenv import load_dotenv

        load_dotenv(arquivo, override=False)


def chave_api(provedor: str) -> str | None:
    for nome in ENV_CHAVES.get(provedor, ()):
        valor = os.environ.get(nome, "").strip()
        if valor:
            return valor
    return None
