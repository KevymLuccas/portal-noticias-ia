"""Etapa 2 — redação de matérias originais em pt-BR com IA.

Regras aplicadas em duas camadas:

1. **No prompt**: escrever com palavras próprias, não inventar fatos, atribuir à fonte e nunca
   reproduzir trechos longos.
2. **No código**: a saída é validada (estrutura, nº de parágrafos, categoria, legenda) e
   rejeitada se repetir mais de ``max_palavras_copiadas`` palavras consecutivas da fonte.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from pydantic import BaseModel, Field, ValidationError

from .banco import Banco
from .config import Config
from .ia.base import ErroIA, ProvedorIA
from .modelos_dados import Artigo, ItemFeed
from .texto import copia_excessiva, hashtag, limpar_html, slugify
from .util import ErroTransitorio, com_retentativas, log

SISTEMA = """Você é jornalista de um portal de notícias brasileiro e escreve em português do Brasil.
Sua tarefa é produzir uma matéria ORIGINAL a partir de uma notícia publicada por outro veículo.

Regras obrigatórias:
- Escreva com suas próprias palavras. Nunca copie frases da fonte: no máximo 10 palavras seguidas iguais
  ao original, e apenas em citações curtas entre aspas atribuídas a quem falou.
- Use somente fatos presentes nos dados fornecidos. Não invente números, datas, nomes, falas ou
  consequências. Quando algo não estiver claro, diga que a informação não foi detalhada.
- Atribua as informações à fonte (ex.: "segundo o {fonte}").
- Tom jornalístico, claro, neutro e acessível. Sem sensacionalismo, sem opinião, sem clickbait.
- O corpo deve ter de {min_p} a {max_p} parágrafos em Markdown (sem título no corpo, sem HTML,
  sem links e sem a seção de fonte — o portal adiciona a fonte automaticamente).
- A legenda para redes sociais deve ter no máximo 2 frases e terminar com 3 a 5 hashtags.
- Responda APENAS com um objeto JSON válido, sem texto antes ou depois, sem blocos de código."""

FORMATO = """{
  "titulo": "título original, informativo, até 110 caracteres",
  "subtitulo": "linha fina com 1 frase, até 200 caracteres",
  "corpo_markdown": "parágrafo 1\\n\\nparágrafo 2\\n\\nparágrafo 3",
  "tags": ["3 a 6 tags curtas"],
  "categoria": "uma das categorias permitidas",
  "legenda_social": "legenda curta com hashtags"
}"""


class ErroRedacao(Exception):
    """A matéria não pôde ser escrita ou foi rejeitada pelas verificações."""


class LimiteAtingido(Exception):
    """Limite diário de artigos, tokens ou custo atingido."""


class SaidaIA(BaseModel):
    titulo: str = Field(min_length=8, max_length=180)
    subtitulo: str = Field(min_length=10, max_length=320)
    corpo_markdown: str = Field(min_length=200)
    tags: list[str] = Field(default_factory=list)
    categoria: str = ""
    legenda_social: str = ""


def montar_prompt(
    item: ItemFeed, cfg: Config, texto_pagina: str = "", instrucao_extra: str = ""
) -> str:
    cat = cfg.categoria(item.categoria)
    cat_nome = cat.nome if cat else item.categoria
    dados = {
        "titulo_original": item.titulo,
        "resumo": item.resumo[:1500],
        "fonte": item.fonte,
        "url": item.url,
        "categoria": cat_nome,
        "categoria_slug": cat.slug if cat else item.categoria,
        "categorias_permitidas": [c.nome for c in cfg.categorias] or [cat_nome],
        "publicado_em": item.publicado_em.isoformat() if item.publicado_em else None,
        "instrucao_extra": instrucao_extra or None,
    }
    partes = [
        "Escreva uma matéria original sobre a notícia descrita nos dados abaixo.",
        f"Categoria sugerida: {cat_nome}.",
    ]
    if texto_pagina:
        partes.append(
            "Texto da página original, APENAS para contexto (não copie frases dele):\n\"\"\"\n"
            + texto_pagina[: cfg.redacao.max_caracteres_fonte]
            + "\n\"\"\""
        )
    if instrucao_extra:
        partes.append("ATENÇÃO: " + instrucao_extra)
    partes.append("Formato da resposta (JSON):\n" + FORMATO)
    partes.append("<dados>" + json.dumps(dados, ensure_ascii=False) + "</dados>")
    return "\n\n".join(partes)


def sistema_prompt(cfg: Config, fonte: str) -> str:
    return SISTEMA.format(
        fonte=fonte, min_p=cfg.redacao.min_paragrafos, max_p=cfg.redacao.max_paragrafos
    )


def extrair_json(texto: str) -> dict:
    """Aceita JSON puro, cercado por ```json ... ``` ou com texto ao redor."""
    texto = texto.strip()
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto, flags=re.IGNORECASE)
    try:
        dados = json.loads(texto)
    except json.JSONDecodeError:
        ini, fim = texto.find("{"), texto.rfind("}")
        if ini < 0 or fim <= ini:
            raise ErroRedacao("a IA não retornou JSON")
        try:
            dados = json.loads(texto[ini : fim + 1])
        except json.JSONDecodeError as exc:
            raise ErroRedacao(f"JSON inválido retornado pela IA: {exc}") from exc
    if not isinstance(dados, dict):
        raise ErroRedacao("a IA não retornou um objeto JSON")
    return dados


def paragrafos(corpo: str) -> list[str]:
    blocos = [b.strip() for b in re.split(r"\n\s*\n", corpo.strip()) if b.strip()]
    return [b for b in blocos if not re.match(r"^(#|[-*+] |\d+\. |>)", b)]


def _limpar_tags(tags: list[str], titulo: str, cat_nome: str) -> list[str]:
    limpas: list[str] = []
    for t in tags:
        t = re.sub(r"\s+", " ", str(t).strip().lstrip("#")).strip()
        if 1 < len(t) <= 40 and t.lower() not in {x.lower() for x in limpas}:
            limpas.append(t)
    if cat_nome.lower() not in {x.lower() for x in limpas}:
        limpas.insert(0, cat_nome)
    return limpas[:8]


def normalizar_saida(saida: SaidaIA, item: ItemFeed, cfg: Config) -> SaidaIA:
    """Ajustes não destrutivos: categoria válida, nº máximo de parágrafos, tags e hashtags."""
    cat = cfg.categoria(saida.categoria) or cfg.categoria(item.categoria)
    cat_nome = cat.nome if cat else item.categoria
    saida.titulo = limpar_html(saida.titulo).strip(" \"'")
    saida.subtitulo = limpar_html(saida.subtitulo)
    saida.categoria = cat.slug if cat else item.categoria
    ps = paragrafos(saida.corpo_markdown)
    if len(ps) < cfg.redacao.min_paragrafos:
        raise ErroRedacao(f"texto com {len(ps)} parágrafo(s); o mínimo é {cfg.redacao.min_paragrafos}")
    if len(ps) > cfg.redacao.max_paragrafos:
        blocos = [b.strip() for b in re.split(r"\n\s*\n", saida.corpo_markdown.strip()) if b.strip()]
        mantidos, contagem = [], 0
        for b in blocos:
            if b in ps:
                contagem += 1
                if contagem > cfg.redacao.max_paragrafos:
                    break
            mantidos.append(b)
        saida.corpo_markdown = "\n\n".join(mantidos)
    saida.tags = _limpar_tags(saida.tags, saida.titulo, cat_nome)
    legenda = (saida.legenda_social or saida.titulo).strip()[:1800]
    if "#" not in legenda:
        legenda += "\n\n" + " ".join(h for h in (hashtag(t) for t in saida.tags[:4]) if h)
    saida.legenda_social = legenda
    return saida


@dataclass
class Orcamento:
    """Controla os limites diários de tokens e custo."""

    cfg: Config
    banco: Banco
    dia: date

    def verificar(self) -> None:
        tokens, custo = self.banco.uso_no_dia(self.dia)
        lim = self.cfg.limites
        if lim.tokens_por_dia and tokens >= lim.tokens_por_dia:
            raise LimiteAtingido(f"limite diário de tokens atingido ({tokens}/{lim.tokens_por_dia})")
        if lim.custo_maximo_dia_usd and custo >= lim.custo_maximo_dia_usd:
            raise LimiteAtingido(
                f"limite diário de custo atingido (US$ {custo:.4f}/{lim.custo_maximo_dia_usd:.2f})"
            )

    def custo(self, entrada: int, saida: int) -> float:
        ia = self.cfg.ia
        return entrada / 1e6 * ia.preco_entrada_por_milhao + saida / 1e6 * ia.preco_saida_por_milhao


def _erro_transitorio_ia(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and (status == 429 or status >= 500):
        return True
    nome = type(exc).__name__.lower()
    return any(p in nome for p in ("ratelimit", "timeout", "connection", "internalserver", "overloaded", "unavailable"))


class Redator:
    def __init__(
        self,
        cfg: Config,
        provedor: ProvedorIA,
        banco: Banco,
        dia: date,
        agora: Callable[[], datetime],
        dormir: Callable[[float], None] | None = None,
    ):
        self.cfg = cfg
        self.provedor = provedor
        self.banco = banco
        self.dia = dia
        self.agora = agora
        self.orcamento = Orcamento(cfg, banco, dia)
        self._dormir = dormir

    def _chamar(self, sistema: str, usuario: str):
        self.orcamento.verificar()

        def _uma() -> object:
            try:
                return self.provedor.gerar(sistema, usuario)
            except ErroIA:
                raise
            except Exception as exc:
                if _erro_transitorio_ia(exc):
                    raise ErroTransitorio(str(exc)) from exc
                raise ErroIA(f"{type(exc).__name__}: {exc}") from exc

        kwargs = {"dormir": self._dormir} if self._dormir else {}
        resp = com_retentativas(_uma, tentativas=3, base=2.0, descricao=f"IA {self.provedor.nome}", **kwargs)
        custo = self.orcamento.custo(resp.tokens_entrada, resp.tokens_saida)
        self.banco.registrar_uso(
            self.agora(), self.dia, self.provedor.nome, self.provedor.modelo, resp.tokens_entrada, resp.tokens_saida, custo
        )
        return resp

    def escrever(self, item: ItemFeed, texto_pagina: str = "") -> Artigo:
        sistema = sistema_prompt(self.cfg, item.fonte)
        fonte_completa = "\n".join([item.titulo, item.resumo, texto_pagina])
        limite = self.cfg.redacao.max_palavras_copiadas
        instrucao = ""
        ultimo_erro = "sem tentativas"
        tok_in = tok_out = 0
        for tentativa in range(1, self.cfg.redacao.tentativas + 1):
            resp = self._chamar(sistema, montar_prompt(item, self.cfg, texto_pagina, instrucao))
            tok_in += resp.tokens_entrada
            tok_out += resp.tokens_saida
            try:
                saida = SaidaIA.model_validate(extrair_json(resp.texto))
                saida = normalizar_saida(saida, item, self.cfg)
            except (ValidationError, ErroRedacao) as exc:
                ultimo_erro = f"saída inválida: {str(exc).splitlines()[0]}"
                instrucao = "Sua resposta anterior não seguiu o formato. Responda somente com o JSON pedido."
                log.info("tentativa %d rejeitada (%s)", tentativa, ultimo_erro)
                continue
            gerado = "\n".join([saida.titulo, saida.subtitulo, saida.corpo_markdown, saida.legenda_social])
            excesso, tamanho, trecho = copia_excessiva(gerado, fonte_completa, limite)
            if excesso:
                ultimo_erro = f"cópia de {tamanho} palavras consecutivas da fonte (limite {limite})"
                instrucao = (
                    f"Sua versão anterior repetiu literalmente um trecho da fonte ({tamanho} palavras: "
                    f"\"{' '.join(trecho.split()[:12])}…\"). Reescreva TUDO com outras palavras."
                )
                log.info("tentativa %d rejeitada: %s", tentativa, ultimo_erro)
                continue
            return Artigo(
                slug=self.banco.slug_disponivel(slugify(saida.titulo, 70)),
                titulo=saida.titulo,
                subtitulo=saida.subtitulo,
                corpo_md=saida.corpo_markdown.strip(),
                tags=saida.tags,
                categoria=saida.categoria,
                legenda=saida.legenda_social,
                fonte_nome=item.fonte,
                fonte_url=item.url,
                criado_em=self.agora(),
                provedor=self.provedor.nome,
                modelo=self.provedor.modelo,
                item_id=item.id,
                tokens_entrada=tok_in,
                tokens_saida=tok_out,
            )
        raise ErroRedacao(ultimo_erro)
