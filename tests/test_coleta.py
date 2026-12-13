from datetime import timedelta

import httpx
import pytest
from conftest import AGORA, FEEDS

from portal_noticias_ia import USER_AGENT_PADRAO
from portal_noticias_ia.banco import Banco
from portal_noticias_ia.coleta import coletar, interpretar_feed
from portal_noticias_ia.extracao import LeitorPaginas, extrair_texto_html

RSS_MINIMO = """<?xml version="1.0"?><rss version="2.0"><channel><title>Fonte HTTP</title>
<item><title>{titulo}</title><link>{link}</link><description>Resumo &lt;b&gt;com HTML&lt;/b&gt;.</description>
<pubDate>{data}</pubDate></item></channel></rss>"""


def test_interpretar_rss():
    itens = interpretar_feed((FEEDS / "tecnologia.xml").read_bytes(), "tecnologia", "Minha Fonte")
    assert len(itens) == 6
    primeiro = itens[0]
    assert primeiro.fonte == "Minha Fonte"
    assert primeiro.categoria == "tecnologia"
    assert primeiro.publicado_em is not None and primeiro.publicado_em.tzinfo is not None
    assert "utm_source" in primeiro.url and "utm_source" not in primeiro.url_norm
    assert "<" not in primeiro.resumo


def test_interpretar_atom_usa_titulo_do_feed_como_fonte():
    itens = interpretar_feed((FEEDS / "ciencia.xml").read_bytes(), "ciencia")
    assert len(itens) == 6
    assert itens[0].fonte == "Ciência Exemplo"
    assert itens[0].resumo


def test_interpretar_respeita_max_itens():
    assert len(interpretar_feed((FEEDS / "economia.xml").read_bytes(), "economia", max_itens=2)) == 2


def test_coletar_feeds_locais(cfg):
    with Banco(":memory:") as banco:
        res = coletar(cfg, banco, agora=AGORA)
        assert res.novos == {"tecnologia": 6, "economia": 6, "ciencia": 6}
        assert res.lidos == {"tecnologia": 6, "economia": 6, "ciencia": 6}
        assert res.erros == []
        assert len(banco.itens_pendentes()) == 18


def test_coletar_duas_vezes_nao_duplica(cfg):
    with Banco(":memory:") as banco:
        coletar(cfg, banco, agora=AGORA)
        res = coletar(cfg, banco, agora=AGORA)
        assert res.total_novos == 0
        assert res.duplicados == 18


def test_dedupe_por_url_normalizada(cfg):
    with Banco(":memory:") as banco:
        coletar(cfg, banco, agora=AGORA)
        assert banco.existe_url("https://tecnologia.example.com/2026/12/assistente-voz-offline")


def test_dedupe_por_titulo_parecido(fazer_cfg, tmp_path):
    a = tmp_path / "a.xml"
    b = tmp_path / "b.xml"
    data = "Fri, 11 Dec 2026 10:00:00 -0300"
    a.write_text(RSS_MINIMO.format(titulo="Banco Central mantém a taxa de juros em 10,5% ao ano", link="https://a.example/1", data=data), encoding="utf-8")
    b.write_text(RSS_MINIMO.format(titulo="Banco Central mantém taxa de juros em 10,5% ao ano", link="https://b.example/outra", data=data), encoding="utf-8")
    cfg = fazer_cfg(categorias=[{"nome": "Economia", "feeds": [str(a), str(b)]}])
    with Banco(":memory:") as banco:
        res = coletar(cfg, banco, agora=AGORA)
        assert res.novos["economia"] == 1
        assert res.duplicados == 1
        assert banco.contar_itens() == {"novo": 1, "duplicado": 1}


def test_filtro_de_idade(fazer_cfg):
    cfg = fazer_cfg(coleta={"idade_maxima_horas": 24})
    with Banco(":memory:") as banco:
        res = coletar(cfg, banco, agora=AGORA)
        # Só as notícias das últimas 24h antes de 12/12 15:00 UTC passam.
        assert 0 < res.total_novos < 18
        assert res.antigos == 18 - res.total_novos
        for item in banco.itens_pendentes():
            assert AGORA - item.publicado_em <= timedelta(hours=24)


def test_feed_quebrado_nao_derruba_os_outros(fazer_cfg, tmp_path):
    cfg = fazer_cfg(categorias=[
        {"nome": "Tecnologia", "feeds": [str(tmp_path / "nao-existe.xml"), str(FEEDS / "tecnologia.xml")]},
    ])
    with Banco(":memory:") as banco:
        res = coletar(cfg, banco, agora=AGORA)
        assert res.novos["tecnologia"] == 6
        assert len(res.erros) == 1 and "nao-existe.xml" in res.erros[0]


def test_feed_file_url(fazer_cfg):
    cfg = fazer_cfg(categorias=[{"nome": "Ciência", "feeds": [(FEEDS / "ciencia.xml").as_uri()]}])
    with Banco(":memory:") as banco:
        assert coletar(cfg, banco, agora=AGORA).novos["ciencia"] == 6


def test_feed_http_com_user_agent_e_retentativa(fazer_cfg, monkeypatch):
    monkeypatch.setattr("portal_noticias_ia.util.time.sleep", lambda s: None)
    pedidos = []

    def responder(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        if len(pedidos) == 1:
            return httpx.Response(503)
        corpo = RSS_MINIMO.format(titulo="Notícia vinda por HTTP", link="https://fonte.example/n1",
                                  data="Sat, 12 Dec 2026 10:00:00 -0300")
        return httpx.Response(200, text=corpo, headers={"content-type": "application/rss+xml"})

    cfg = fazer_cfg(categorias=[{"nome": "Brasil", "feeds": ["https://fonte.example/rss"]}])
    with Banco(":memory:") as banco, httpx.Client(transport=httpx.MockTransport(responder)) as cli:
        res = coletar(cfg, banco, cli, agora=AGORA)
    assert res.novos["brasil"] == 1
    assert len(pedidos) == 2
    assert pedidos[-1].headers["User-Agent"] == USER_AGENT_PADRAO
    assert "PortalNoticiasIA/1.0" in USER_AGENT_PADRAO and "github.com" in USER_AGENT_PADRAO


def test_feed_http_404_vira_erro(fazer_cfg):
    cfg = fazer_cfg(categorias=[{"nome": "Brasil", "feeds": ["https://fonte.example/rss"]}])
    with Banco(":memory:") as banco, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as cli:
        res = coletar(cfg, banco, cli, agora=AGORA)
    assert res.novos["brasil"] == 0 and len(res.erros) == 1


# ---- extração do texto da página (respeitando robots.txt) -------------------
PAGINA = """<html><head><title>x</title><script>var a=1;</script></head><body>
<nav>Menu Home Contato</nav><article><h1>Título</h1>
<p>Primeiro parágrafo da matéria com informações suficientes para ser considerado texto.</p>
<p>Segundo parágrafo da matéria, também com conteúdo relevante para o leitor.</p></article>
<footer>Rodapé com direitos</footer></body></html>"""


def _transporte(robots: str, status_robots: int = 200):
    pedidos = []

    def responder(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        if req.url.path == "/robots.txt":
            return httpx.Response(status_robots, text=robots)
        return httpx.Response(200, text=PAGINA, headers={"content-type": "text/html; charset=utf-8"})

    return httpx.Client(transport=httpx.MockTransport(responder)), pedidos


def test_extrair_texto_html_pega_paragrafos_do_article():
    texto = extrair_texto_html(PAGINA)
    assert "Primeiro parágrafo" in texto and "Segundo parágrafo" in texto
    assert "Menu" not in texto and "var a" not in texto


def test_leitor_respeita_robots_bloqueado():
    cli, pedidos = _transporte("User-agent: *\nDisallow: /")
    leitor = LeitorPaginas(cli, USER_AGENT_PADRAO)
    assert leitor.texto_principal("https://site.example/noticia") == ""
    assert [p.url.path for p in pedidos] == ["/robots.txt"]


def test_leitor_le_pagina_permitida_com_user_agent():
    cli, pedidos = _transporte("User-agent: *\nDisallow: /privado/")
    leitor = LeitorPaginas(cli, USER_AGENT_PADRAO)
    texto = leitor.texto_principal("https://site.example/noticia")
    assert "Primeiro parágrafo" in texto
    assert all(p.headers["User-Agent"] == USER_AGENT_PADRAO for p in pedidos)
    leitor.texto_principal("https://site.example/outra")
    assert sum(p.url.path == "/robots.txt" for p in pedidos) == 1  # cache por domínio


@pytest.mark.parametrize("status,esperado", [(404, True), (403, False)])
def test_leitor_robots_ausente_ou_proibido(status, esperado):
    cli, _ = _transporte("", status)
    assert LeitorPaginas(cli, USER_AGENT_PADRAO).permitido("https://site.example/x") is esperado
