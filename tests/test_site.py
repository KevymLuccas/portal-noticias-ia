"""Build completo do site (modo demo, feeds locais) + validação de HTML, links, JSON-LD, RSS e sitemap."""

import json
import re

import pytest
from conftest import AGORA, config_dados
from validacao_site import _Coletor, validar_site

from portal_noticias_ia.config import Config
from portal_noticias_ia.pipeline import Pipeline
from portal_noticias_ia.site import MARCADOR, ErroSite, construir_site

URL = "https://noticias.exemplo.com.br"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    base = tmp_path_factory.mktemp("site")
    cfg = Config.model_validate(config_dados(site={"itens_por_pagina": 4}))
    cfg.base_dir = base
    rel = Pipeline(cfg, agora=lambda: AGORA).rodar(publicar=False, redes=False)
    assert not rel.erros, rel.erros
    return cfg, rel


def test_pipeline_demo_gera_18_materias(site):
    cfg, rel = site
    assert len(rel.escritos) == 18 and rel.rejeitados == []
    assert rel.coleta.novos == {"tecnologia": 6, "economia": 6, "ciencia": 6}


def test_arquivos_principais_existem(site):
    cfg, rel = site
    saida = cfg.dir_saida
    for nome in ("index.html", "busca.html", "sobre.html", "404.html", "rss.xml", "sitemap.xml", "robots.txt",
                 "busca.json", "assets/busca-dados.js", "favicon.svg", MARCADOR):
        assert (saida / nome).exists(), nome
    assert len(list((saida / "noticia").glob("*.html"))) == 18
    # 6 matérias por categoria e 4 por página -> 2 páginas por categoria
    assert (saida / "categoria" / "tecnologia.html").exists() and (saida / "categoria" / "tecnologia-2.html").exists()


def test_validacao_completa_sem_problemas(site):
    cfg, _ = site
    r = validar_site(cfg.dir_saida, URL)
    assert r.problemas == []
    assert r.paginas_html == 1 + 6 + 18 + 3
    assert r.artigos_jsonld == 18 and r.itens_rss == 18 and r.itens_busca == 18
    assert r.urls_sitemap == r.paginas_html - 1  # tudo menos a 404
    assert r.links_internos > 500


def test_html_estrito_de_todas_as_paginas(site):
    import html5lib

    cfg, _ = site
    paginas = list(cfg.dir_saida.rglob("*.html"))
    for p in paginas:
        html5lib.HTMLParser(strict=True).parse(p.read_text(encoding="utf-8"))
    assert len(paginas) == 28


def test_jsonld_newsarticle_campos_obrigatorios(site):
    cfg, _ = site
    pagina = next((cfg.dir_saida / "noticia").glob("*.html"))
    c = _Coletor()
    c.feed(pagina.read_text(encoding="utf-8"))
    ld = json.loads(c.jsonld[0])
    assert ld["@type"] == "NewsArticle"
    for campo in ("headline", "datePublished", "author", "publisher", "image", "mainEntityOfPage"):
        assert ld[campo], campo
    assert ld["publisher"]["logo"]["url"] == f"{URL}/favicon.svg"
    assert ld["image"][0].startswith(f"{URL}/imagens/") and ld["image"][0].endswith("/og.png")
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$", ld["datePublished"])


def test_pagina_de_artigo_cita_fonte_e_rotula_ia(site):
    cfg, _ = site
    html = (cfg.dir_saida / "noticia" / "aplicativo-de-transporte-publico-passa-a-mostrar-lotacao-dos-onibus.html").read_text(encoding="utf-8")
    assert "Texto produzido com auxílio de IA a partir de Tecnologia Exemplo" in html
    assert 'href="https://tecnologia.example.com/2026/12/app-lotacao-onibus"' in html
    assert 'loading="lazy"' in html
    assert 'property="og:type" content="article"' in html
    assert 'name="twitter:card" content="summary_large_image"' in html


def test_link_da_fonte_presente(site):
    cfg, _ = site
    html = next((cfg.dir_saida / "noticia").glob("startup-brasileira-*.html")).read_text(encoding="utf-8")
    # O link original (com utm) é preservado para a fonte; a deduplicação usa a URL normalizada.
    assert "tecnologia.example.com/2026/12/assistente-voz-offline" in html


def test_busca_json_e_js_iguais(site):
    cfg, _ = site
    dados = json.loads((cfg.dir_saida / "busca.json").read_text(encoding="utf-8"))
    js = (cfg.dir_saida / "assets" / "busca-dados.js").read_text(encoding="utf-8")
    assert js.startswith("window.__BUSCA=") and json.loads(js[len("window.__BUSCA="):-1]) == dados
    assert {"t", "s", "c", "u", "d", "i", "g"} <= set(dados[0])


def test_rss_tem_rotulo_e_fonte(site):
    import feedparser

    cfg, _ = site
    feed = feedparser.parse((cfg.dir_saida / "rss.xml").read_bytes())
    assert feed.feed.title == "Portal Teste"
    assert "auxílio de IA" in feed.entries[0].summary
    assert feed.entries[0].enclosures[0]["type"] == "image/png"


def test_home_lista_mais_recentes_e_categorias(site):
    cfg, _ = site
    html = (cfg.dir_saida / "index.html").read_text(encoding="utf-8")
    assert 'href="categoria/tecnologia.html"' in html
    assert 'href="busca.html"' in html
    assert html.count('href="noticia/') >= 10


def test_saida_nao_vazia_de_terceiros_nao_e_apagada(fazer_cfg):
    cfg = fazer_cfg()
    cfg.dir_saida.mkdir(parents=True)
    (cfg.dir_saida / "importante.txt").write_text("não apague", encoding="utf-8")
    with pytest.raises(ErroSite, match="não está vazia"):
        construir_site(cfg, [])
    assert (cfg.dir_saida / "importante.txt").exists()


def test_site_vazio_tambem_e_valido(fazer_cfg):
    cfg = fazer_cfg()
    construir_site(cfg, [])
    r = validar_site(cfg.dir_saida, URL)
    assert r.problemas == [] and r.artigos_jsonld == 0


def test_rebuild_recria_a_pasta(site):
    cfg, _ = site
    lixo = cfg.dir_saida / "noticia" / "removida.html"
    lixo.write_text("x", encoding="utf-8")
    from portal_noticias_ia.banco import Banco

    with Banco(cfg.arquivo_banco) as b:
        construir_site(cfg, b.artigos())
    assert not lixo.exists()


def test_rebuild_preserva_a_pasta_raiz(fazer_cfg, monkeypatch):
    """A pasta de saída pode ser um volume montado (Docker): limpamos o conteúdo, nunca a pasta em si."""
    import shutil

    cfg = fazer_cfg()
    construir_site(cfg, [])
    original = shutil.rmtree

    def rmtree_vigiado(caminho, *a, **kw):
        assert caminho != cfg.dir_saida, "a raiz da saída não pode ser removida"
        return original(caminho, *a, **kw)

    monkeypatch.setattr(shutil, "rmtree", rmtree_vigiado)
    construir_site(cfg, [])
    assert (cfg.dir_saida / "index.html").exists() and (cfg.dir_saida / MARCADOR).exists()


def test_404_usa_links_a_partir_da_raiz(site, fazer_cfg):
    cfg, _ = site
    html = (cfg.dir_saida / "404.html").read_text(encoding="utf-8")
    assert 'href="/assets/style.css' in html and 'href="/noticia/' in html
    assert 'href="assets/' not in html
    # Em subpasta (GitHub Pages de projeto), a raiz acompanha o caminho de site.url.
    cfg2 = fazer_cfg(site={"url": "https://usuario.github.io/portal"})
    construir_site(cfg2, [])
    assert 'href="/portal/assets/style.css' in (cfg2.dir_saida / "404.html").read_text(encoding="utf-8")
