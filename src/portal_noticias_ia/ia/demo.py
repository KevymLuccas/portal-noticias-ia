"""Provedor ``demo``: offline, determinístico e sem chave.

Serve para experimentar o projeto em minutos e para testes. Ele não "entende" a notícia:
monta um texto de demonstração a partir do título e de um trecho curto do resumo, sempre
com atribuição à fonte. Para matérias de verdade, configure Gemini, ChatGPT, Claude ou Muse.
"""

from __future__ import annotations

import hashlib
import json
import re

from ..texto import STOPWORDS, hashtag, palavras, resumir
from .base import ErroIA, ProvedorIA, RespostaIA, estimar_tokens

_BLOCO = re.compile(r"<dados>\s*(\{.*\})\s*</dados>", re.DOTALL)

_CONTEXTO = {
    "tecnologia": [
        "O anúncio chega em um momento em que empresas e governos discutem como equilibrar inovação, "
        "privacidade e segurança digital. Especialistas do setor costumam lembrar que mudanças desse tipo "
        "levam tempo para chegar ao dia a dia das pessoas.",
        "O tema acompanha uma tendência observada no mercado de tecnologia: produtos cada vez mais "
        "conectados e dependentes de dados. Isso amplia as oportunidades, mas também a responsabilidade "
        "de quem desenvolve e de quem regula.",
    ],
    "economia": [
        "O assunto mexe com o bolso de consumidores e com o planejamento de empresas. Analistas "
        "costumam recomendar cautela na leitura de números isolados e atenção à tendência dos próximos meses.",
        "Indicadores como esse ajudam a entender o ritmo da atividade econômica e influenciam decisões "
        "sobre juros, crédito e investimentos. O efeito prático, porém, depende de outros fatores.",
    ],
    "ciencia": [
        "Resultados científicos costumam passar por revisão de outros pesquisadores e precisam ser "
        "confirmados por novos estudos antes de virar consenso. Ainda assim, o trabalho abre caminhos "
        "para novas perguntas.",
        "A pesquisa reforça a importância do investimento contínuo em ciência de base, que muitas vezes "
        "leva anos até gerar aplicações práticas para a sociedade.",
    ],
}
_CONTEXTO_GERAL = [
    "O tema deve continuar em discussão nos próximos dias, à medida que novas informações forem divulgadas "
    "pelas partes envolvidas.",
    "Ainda não está claro qual será o impacto no longo prazo, e novos desdobramentos podem mudar o cenário "
    "descrito até aqui.",
]

_ABERTURAS = [
    "De acordo com {fonte}, {trecho}",
    "Segundo informações publicadas por {fonte}, {trecho}",
    "Reportagem de {fonte} mostra que {trecho}",
]


def _hash(texto: str) -> int:
    return int(hashlib.sha256(texto.encode("utf-8")).hexdigest()[:8], 16)


def _trecho_curto(texto: str, max_palavras: int = 16) -> str:
    """Primeira frase do resumo, cortada para no máximo ``max_palavras`` palavras."""
    frase = re.split(r"(?<=[.!?])\s+", texto.strip(), maxsplit=1)[0]
    tokens = frase.split()
    if len(tokens) > max_palavras:
        frase = " ".join(tokens[:max_palavras]).rstrip(",;:") + "…"
    frase = frase.rstrip(".")
    return (frase[:1].lower() + frase[1:]) if frase else "há novidades sobre o assunto"


def _tags(titulo: str, categoria: str) -> list[str]:
    """Heurística simples: as palavras mais longas do título (substantivos costumam ser as maiores)."""
    candidatas: list[tuple[int, str]] = []
    for pos, bruto in enumerate(re.findall(r"[\wÀ-ÿ]+", titulo)):
        p = palavras(bruto)
        if not p or p[0] in STOPWORDS or len(bruto) < 5 or bruto.isdigit():
            continue
        tag = bruto[:1].upper() + bruto[1:].lower() if not bruto.isupper() else bruto
        if tag.lower() not in {c[1].lower() for c in candidatas} and tag.lower() != categoria.lower():
            candidatas.append((pos, tag))
    escolhidas = sorted(sorted(candidatas, key=lambda c: -len(c[1]))[:3])
    tags = [categoria] + [t for _, t in escolhidas]
    return tags if len(tags) >= 3 else tags + ["Notícias", "Brasil"][: 3 - len(tags)]


class ProvedorDemo(ProvedorIA):
    nome = "demo"
    pago = False

    def __init__(self, modelo: str = "demo-1", temperatura: float = 0.0, max_tokens: int = 1800):
        super().__init__(modelo, temperatura, max_tokens)

    def gerar(self, sistema: str, usuario: str) -> RespostaIA:
        m = _BLOCO.search(usuario)
        if not m:
            raise ErroIA("prompt sem bloco <dados> — o provedor demo precisa dele")
        dados = json.loads(m.group(1))
        titulo = dados.get("titulo_original", "").strip() or "Notícia"
        resumo = dados.get("resumo", "")
        fonte = dados.get("fonte", "a fonte original")
        categoria_nome = dados.get("categoria", "Notícias")
        cat_slug = dados.get("categoria_slug", "")
        h = _hash(titulo)

        abertura = _ABERTURAS[h % len(_ABERTURAS)].format(fonte=fonte, trecho=_trecho_curto(resumo)) + "."
        abertura += " A informação foi destaque entre as notícias do dia e chamou atenção pela relevância do tema."
        pool = _CONTEXTO.get(cat_slug, _CONTEXTO_GERAL)
        p2 = pool[h % len(pool)]
        p3 = _CONTEXTO_GERAL[(h // 7) % len(_CONTEXTO_GERAL)] + (
            " Até a publicação desta matéria, os detalhes divulgados se limitavam ao que foi informado pela fonte."
        )
        p4 = (
            f"Esta é uma matéria de demonstração gerada no modo **demo** do Portal de Notícias IA. "
            f"Para conferir todos os detalhes, leia a publicação original de {fonte}."
        )
        if dados.get("instrucao_extra"):
            p2 = "Em linhas gerais, o assunto merece acompanhamento atento nos próximos dias."
        corpo = "\n\n".join([abertura, p2, p3, p4])
        tags = _tags(titulo, categoria_nome)
        hashtags = " ".join(t for t in (hashtag(x) for x in tags[:4]) if t)
        frases = re.split(r"(?<=[.!?])\s+", resumo.strip())
        if len(frases) > 1 and 6 <= len(frases[1].split()) <= 22:
            segunda = frases[1].strip().rstrip(".!?")
            subtitulo = f"{segunda}, segundo {fonte}."
        else:
            subtitulo = resumir(
                f"{categoria_nome}: o que se sabe até agora sobre o assunto, com base em informações de {fonte}", 150
            )
        saida = {
            "titulo": titulo,
            "subtitulo": subtitulo,
            "corpo_markdown": corpo,
            "tags": tags,
            "categoria": categoria_nome,
            "legenda_social": f"{titulo}\n\nEntenda o caso no portal. {hashtags}",
        }
        texto = json.dumps(saida, ensure_ascii=False)
        return RespostaIA(texto, estimar_tokens(sistema + usuario), estimar_tokens(texto))
