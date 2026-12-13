"""Estruturas de dados compartilhadas pelo pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ItemFeed:
    """Uma notícia encontrada em um feed RSS/Atom."""

    url: str
    titulo: str
    resumo: str
    categoria: str  # slug da categoria
    fonte: str
    publicado_em: datetime | None = None
    id: int | None = None
    url_norm: str = ""
    status: str = "novo"


@dataclass
class Artigo:
    """Matéria original escrita pela IA."""

    slug: str
    titulo: str
    subtitulo: str
    corpo_md: str
    tags: list[str]
    categoria: str  # slug
    legenda: str
    fonte_nome: str
    fonte_url: str
    criado_em: datetime
    provedor: str = "demo"
    modelo: str = ""
    item_id: int | None = None
    id: int | None = None
    tokens_entrada: int = 0
    tokens_saida: int = 0
    imagens: dict[str, str] = field(default_factory=dict)  # tipo -> caminho relativo em data/midia

    @property
    def rotulo_ia(self) -> str:
        return f"Texto produzido com auxílio de IA a partir de {self.fonte_nome}"
