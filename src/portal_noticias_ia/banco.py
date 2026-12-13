"""Estado persistente em SQLite: itens coletados, artigos, uso de IA e postagens."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from .modelos_dados import Artigo, ItemFeed

ESQUEMA = """
CREATE TABLE IF NOT EXISTS itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    url_norm TEXT NOT NULL UNIQUE,
    titulo TEXT NOT NULL,
    titulo_norm TEXT NOT NULL,
    resumo TEXT NOT NULL DEFAULT '',
    categoria TEXT NOT NULL,
    fonte TEXT NOT NULL DEFAULT '',
    publicado_em TEXT,
    coletado_em TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'novo',
    motivo TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_itens_status ON itens(status);

CREATE TABLE IF NOT EXISTS artigos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER REFERENCES itens(id),
    slug TEXT NOT NULL UNIQUE,
    titulo TEXT NOT NULL,
    subtitulo TEXT NOT NULL,
    corpo_md TEXT NOT NULL,
    tags TEXT NOT NULL,
    categoria TEXT NOT NULL,
    legenda TEXT NOT NULL,
    fonte_nome TEXT NOT NULL,
    fonte_url TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    dia TEXT NOT NULL,
    provedor TEXT NOT NULL,
    modelo TEXT NOT NULL,
    tokens_entrada INTEGER NOT NULL DEFAULT 0,
    tokens_saida INTEGER NOT NULL DEFAULT 0,
    imagens TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_artigos_dia ON artigos(dia);

CREATE TABLE IF NOT EXISTS uso_ia (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL,
    dia TEXT NOT NULL,
    provedor TEXT NOT NULL,
    modelo TEXT NOT NULL,
    tokens_entrada INTEGER NOT NULL,
    tokens_saida INTEGER NOT NULL,
    custo_usd REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_uso_dia ON uso_ia(dia);

CREATE TABLE IF NOT EXISTS postagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artigo_id INTEGER NOT NULL REFERENCES artigos(id),
    rede TEXT NOT NULL,
    status TEXT NOT NULL,
    detalhe TEXT NOT NULL DEFAULT '',
    quando TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_postagens ON postagens(artigo_id, rede);
"""


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _dt(valor: str | None) -> datetime | None:
    return datetime.fromisoformat(valor) if valor else None


class Banco:
    def __init__(self, caminho: str | Path):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.caminho)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self.con.commit()

    def fechar(self) -> None:
        self.con.close()

    def __enter__(self) -> "Banco":
        return self

    def __exit__(self, *exc: object) -> None:
        self.fechar()

    # ---- itens --------------------------------------------------------
    def existe_url(self, url_norm: str) -> bool:
        return self.con.execute("SELECT 1 FROM itens WHERE url_norm = ?", (url_norm,)).fetchone() is not None

    def titulos_recentes(self, limite: int = 2000) -> list[str]:
        linhas = self.con.execute("SELECT titulo FROM itens ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
        return [r["titulo"] for r in linhas]

    def inserir_item(self, item: ItemFeed, agora: datetime) -> int:
        from .texto import normalizar_titulo

        cur = self.con.execute(
            "INSERT INTO itens (url, url_norm, titulo, titulo_norm, resumo, categoria, fonte, publicado_em, coletado_em, status)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                item.url,
                item.url_norm,
                item.titulo,
                normalizar_titulo(item.titulo),
                item.resumo,
                item.categoria,
                item.fonte,
                _iso(item.publicado_em),
                _iso(agora),
                item.status,
            ),
        )
        self.con.commit()
        item.id = int(cur.lastrowid)
        return item.id

    def itens_pendentes(self, limite: int | None = None) -> list[ItemFeed]:
        sql = "SELECT * FROM itens WHERE status = 'novo' ORDER BY COALESCE(publicado_em, coletado_em) DESC, id DESC"
        linhas = self.con.execute(sql).fetchall()
        itens = [self._item(r) for r in linhas]
        return itens[:limite] if limite is not None else itens

    def marcar_item(self, item_id: int, status: str, motivo: str = "") -> None:
        self.con.execute("UPDATE itens SET status = ?, motivo = ? WHERE id = ?", (status, motivo[:500], item_id))
        self.con.commit()

    def contar_itens(self) -> dict[str, int]:
        linhas = self.con.execute("SELECT status, COUNT(*) n FROM itens GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in linhas}

    @staticmethod
    def _item(r: sqlite3.Row) -> ItemFeed:
        return ItemFeed(
            id=r["id"],
            url=r["url"],
            url_norm=r["url_norm"],
            titulo=r["titulo"],
            resumo=r["resumo"],
            categoria=r["categoria"],
            fonte=r["fonte"],
            publicado_em=_dt(r["publicado_em"]),
            status=r["status"],
        )

    # ---- artigos ------------------------------------------------------
    def slug_disponivel(self, slug: str) -> str:
        base, n = slug, 2
        while self.con.execute("SELECT 1 FROM artigos WHERE slug = ?", (slug,)).fetchone():
            slug = f"{base}-{n}"
            n += 1
        return slug

    def salvar_artigo(self, art: Artigo, dia: date) -> int:
        cur = self.con.execute(
            "INSERT INTO artigos (item_id, slug, titulo, subtitulo, corpo_md, tags, categoria, legenda, fonte_nome,"
            " fonte_url, criado_em, dia, provedor, modelo, tokens_entrada, tokens_saida, imagens)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                art.item_id,
                art.slug,
                art.titulo,
                art.subtitulo,
                art.corpo_md,
                json.dumps(art.tags, ensure_ascii=False),
                art.categoria,
                art.legenda,
                art.fonte_nome,
                art.fonte_url,
                _iso(art.criado_em),
                dia.isoformat(),
                art.provedor,
                art.modelo,
                art.tokens_entrada,
                art.tokens_saida,
                json.dumps(art.imagens),
            ),
        )
        self.con.commit()
        art.id = int(cur.lastrowid)
        return art.id

    def atualizar_imagens(self, artigo_id: int, imagens: dict[str, str]) -> None:
        self.con.execute("UPDATE artigos SET imagens = ? WHERE id = ?", (json.dumps(imagens), artigo_id))
        self.con.commit()

    def artigos(self, limite: int | None = None) -> list[Artigo]:
        sql = "SELECT * FROM artigos ORDER BY criado_em DESC, id DESC"
        if limite is not None:
            sql += f" LIMIT {int(limite)}"
        return [self._artigo(r) for r in self.con.execute(sql).fetchall()]

    def artigo(self, artigo_id: int) -> Artigo | None:
        r = self.con.execute("SELECT * FROM artigos WHERE id = ?", (artigo_id,)).fetchone()
        return self._artigo(r) if r else None

    def artigos_no_dia(self, dia: date) -> int:
        return self.con.execute("SELECT COUNT(*) FROM artigos WHERE dia = ?", (dia.isoformat(),)).fetchone()[0]

    @staticmethod
    def _artigo(r: sqlite3.Row) -> Artigo:
        return Artigo(
            id=r["id"],
            item_id=r["item_id"],
            slug=r["slug"],
            titulo=r["titulo"],
            subtitulo=r["subtitulo"],
            corpo_md=r["corpo_md"],
            tags=json.loads(r["tags"]),
            categoria=r["categoria"],
            legenda=r["legenda"],
            fonte_nome=r["fonte_nome"],
            fonte_url=r["fonte_url"],
            criado_em=datetime.fromisoformat(r["criado_em"]),
            provedor=r["provedor"],
            modelo=r["modelo"],
            tokens_entrada=r["tokens_entrada"],
            tokens_saida=r["tokens_saida"],
            imagens=json.loads(r["imagens"] or "{}"),
        )

    # ---- uso de IA ----------------------------------------------------
    def registrar_uso(
        self, quando: datetime, dia: date, provedor: str, modelo: str, entrada: int, saida: int, custo: float
    ) -> None:
        self.con.execute(
            "INSERT INTO uso_ia (quando, dia, provedor, modelo, tokens_entrada, tokens_saida, custo_usd)"
            " VALUES (?,?,?,?,?,?,?)",
            (_iso(quando), dia.isoformat(), provedor, modelo, int(entrada), int(saida), float(custo)),
        )
        self.con.commit()

    def uso_no_dia(self, dia: date) -> tuple[int, float]:
        r = self.con.execute(
            "SELECT COALESCE(SUM(tokens_entrada + tokens_saida), 0) t, COALESCE(SUM(custo_usd), 0) c"
            " FROM uso_ia WHERE dia = ?",
            (dia.isoformat(),),
        ).fetchone()
        return int(r["t"]), float(r["c"])

    # ---- postagens ----------------------------------------------------
    def ja_postado(self, artigo_id: int, rede: str) -> bool:
        return (
            self.con.execute(
                "SELECT 1 FROM postagens WHERE artigo_id = ? AND rede = ? AND status = 'ok'", (artigo_id, rede)
            ).fetchone()
            is not None
        )

    def tentativas_postagem(self, artigo_id: int, rede: str) -> int:
        return self.con.execute(
            "SELECT COUNT(*) FROM postagens WHERE artigo_id = ? AND rede = ? AND status = 'erro'", (artigo_id, rede)
        ).fetchone()[0]

    def registrar_postagem(self, artigo_id: int, rede: str, status: str, detalhe: str, quando: datetime) -> None:
        self.con.execute(
            "INSERT INTO postagens (artigo_id, rede, status, detalhe, quando) VALUES (?,?,?,?,?)",
            (artigo_id, rede, status, detalhe[:1000], _iso(quando)),
        )
        self.con.commit()
