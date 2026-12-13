from portal_noticias_ia.markdown_simples import para_html, para_texto
from portal_noticias_ia.texto import (
    copia_excessiva,
    hashtag,
    limpar_html,
    maior_trecho_copiado,
    normalizar_url,
    resumir,
    similaridade_titulos,
    slugify,
    tempo_leitura,
)


def test_slugify_remove_acentos_e_pontuacao():
    assert slugify("Ciência & Saúde: o que há de novo?") == "ciencia-saude-o-que-ha-de-novo"


def test_slugify_corta_em_palavra_inteira():
    slug = slugify("palavra " * 30, max_len=20)
    assert len(slug) <= 20 and not slug.endswith("-")


def test_slugify_vazio_vira_item():
    assert slugify("!!!") == "item"


def test_limpar_html_remove_tags_e_entidades():
    assert limpar_html("<p>Olá&nbsp;<b>mundo</b> &amp; cia</p>") == "Olá mundo & cia"


def test_normalizar_url_remove_rastreamento_e_padroniza():
    a = normalizar_url("http://www.Exemplo.com/noticia/?utm_source=rss&id=3&fbclid=xyz#topo")
    b = normalizar_url("https://exemplo.com/noticia?id=3")
    assert a == b == "https://exemplo.com/noticia?id=3"


def test_normalizar_url_mantem_parametros_relevantes():
    assert normalizar_url("https://ex.com/a?b=2&a=1") == "https://ex.com/a?a=1&b=2"


def test_similaridade_titulos_iguais_e_diferentes():
    assert similaridade_titulos("Banco Central mantém juros", "banco central mantém JUROS!") == 1.0
    assert similaridade_titulos("Banco Central mantém juros", "Time vence campeonato estadual") < 0.5


def test_similaridade_titulos_quase_iguais():
    a = "Banco Central mantém a taxa de juros em 10,5% ao ano"
    b = "Banco Central mantém taxa de juros em 10,5% ao ano"
    assert similaridade_titulos(a, b) >= 0.82


def test_maior_trecho_copiado_encontra_sequencia():
    fonte = "o rato roeu a roupa do rei de roma e fugiu para o mato"
    gerado = "dizem que o rato roeu a roupa do rei ontem"
    tamanho, trecho = maior_trecho_copiado(gerado, fonte)
    assert tamanho == 7
    assert trecho == "o rato roeu a roupa do rei"


def test_copia_excessiva_respeita_limite_de_25_palavras():
    fonte = " ".join(f"palavra{i}" for i in range(60))
    gerado_26 = "Introdução própria. " + " ".join(f"palavra{i}" for i in range(10, 36))
    gerado_25 = "Introdução própria. " + " ".join(f"palavra{i}" for i in range(10, 35))
    assert copia_excessiva(gerado_26, fonte, 25)[0] is True
    assert copia_excessiva(gerado_26, fonte, 25)[1] == 26
    assert copia_excessiva(gerado_25, fonte, 25)[0] is False


def test_copia_ignora_acentos_e_caixa():
    fonte = "A Agência Espacial Brasileira confirmou o lançamento"
    tamanho, _ = maior_trecho_copiado("a agencia espacial brasileira CONFIRMOU", fonte)
    assert tamanho == 5


def test_tempo_leitura_minimo_um_minuto():
    assert tempo_leitura("curto") == 1
    assert tempo_leitura("palavra " * 1000) == 5


def test_resumir_corta_com_reticencias():
    texto = "uma frase bem longa " * 20
    r = resumir(texto, 50)
    assert len(r) <= 50 and r.endswith("…")


def test_hashtag_camelcase_sem_acentos():
    assert hashtag("inteligência artificial") == "#InteligenciaArtificial"
    assert hashtag("!!!") == ""


def test_markdown_escapa_html_da_ia():
    html = para_html('Texto <script>alert("x")</script> com **negrito**')
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<strong>negrito</strong>" in html


def test_markdown_blocos_listas_titulos_e_links():
    md = "## Contexto\n\n- um\n- dois\n\n> citação\n\nVeja [a fonte](https://ex.com/a)."
    html = para_html(md)
    assert "<h2>Contexto</h2>" in html
    assert "<ul><li>um</li><li>dois</li></ul>" in html
    assert "<blockquote>" in html
    assert 'href="https://ex.com/a"' in html and 'rel="nofollow noopener"' in html


def test_markdown_nao_cria_link_javascript():
    html = para_html("[clique](javascript:alert(1))")
    assert "href" not in html


def test_para_texto_remove_marcacao():
    assert para_texto("## Título\n\n**forte** e [link](https://a.b)") == "Título forte e link"
