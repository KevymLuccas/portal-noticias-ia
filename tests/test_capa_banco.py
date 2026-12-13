from datetime import timedelta

from conftest import AGORA, artigo_exemplo
from PIL import Image

from portal_noticias_ia.banco import Banco
from portal_noticias_ia.capa import (
    TAMANHO_MINI,
    TAMANHO_OG,
    TAMANHO_SOCIAL,
    desenhar_arte,
    desenhar_capa,
    gerar_capas,
    gerar_logo_svg,
    quebrar_linhas,
    carregar_fonte,
)
from portal_noticias_ia.modelos_dados import ItemFeed


def test_gerar_capas_tamanhos(tmp_path):
    imagens = gerar_capas(tmp_path, "minha-materia", "Um título razoavelmente longo para testar a quebra de linhas na capa",
                          "Tecnologia", "#2563eb", "Portal Teste", "noticias.exemplo.com.br", AGORA)
    esperado = {
        "social": TAMANHO_SOCIAL, "social_jpg": TAMANHO_SOCIAL, "og": TAMANHO_OG, "capa": TAMANHO_OG, "mini": TAMANHO_MINI,
    }
    assert set(imagens) == set(esperado)
    for tipo, tamanho in esperado.items():
        caminho = tmp_path / imagens[tipo]
        assert caminho.exists(), tipo
        assert caminho.parent.name == "minha-materia"
        if tamanho:
            with Image.open(caminho) as img:
                assert img.size == tamanho, tipo
    assert TAMANHO_SOCIAL == (1080, 1350) and TAMANHO_OG == (1200, 630)
    with Image.open(tmp_path / imagens["social_jpg"]) as img:
        assert img.format == "JPEG" and img.mode == "RGB"


def test_capa_com_titulo_enorme_nao_quebra():
    img = desenhar_capa("Palavra " * 80, "Economia", "#059669", "Portal", TAMANHO_SOCIAL, "ex.com", AGORA)
    assert img.size == TAMANHO_SOCIAL


def test_arte_sem_texto_do_titulo_tem_tamanho_certo():
    img = desenhar_arte("Título", "Ciência", "#7c3aed", "Portal", (1200, 630))
    assert img.size == (1200, 630)


def test_capas_diferentes_por_titulo():
    a = desenhar_capa("Primeira notícia", "Economia", "#059669", "Portal", TAMANHO_OG, "ex.com", AGORA)
    b = desenhar_capa("Segunda notícia", "Economia", "#059669", "Portal", TAMANHO_OG, "ex.com", AGORA)
    assert a.tobytes() != b.tobytes()


def test_quebrar_linhas_respeita_largura():
    fonte = carregar_fonte(40)
    linhas = quebrar_linhas("uma frase com várias palavras para quebrar em linhas", fonte, 300)
    assert len(linhas) > 1
    assert all(fonte.getlength(l) <= 300 or " " not in l for l in linhas)


def test_logo_svg_valido():
    svg = gerar_logo_svg("Portal de Notícias", "#e11d48")
    assert svg.startswith("<svg") and "#e11d48" in svg


# ---- banco -----------------------------------------------------------------
def _item(n: int, cat: str = "tecnologia") -> ItemFeed:
    return ItemFeed(url=f"https://ex.com/{n}", url_norm=f"https://ex.com/{n}", titulo=f"Notícia {n}", resumo="r",
                    categoria=cat, fonte="F", publicado_em=AGORA - timedelta(hours=n))


def test_banco_itens_pendentes_mais_recentes_primeiro():
    with Banco(":memory:") as b:
        for n in (3, 1, 2):
            b.inserir_item(_item(n), AGORA)
        assert [i.titulo for i in b.itens_pendentes()] == ["Notícia 1", "Notícia 2", "Notícia 3"]
        b.marcar_item(b.itens_pendentes()[0].id, "processado")
        assert len(b.itens_pendentes()) == 2
        assert b.contar_itens() == {"novo": 2, "processado": 1}


def test_banco_artigo_ida_e_volta(tmp_path):
    with Banco(tmp_path / "sub" / "x.sqlite") as b:
        art = artigo_exemplo(tags=["Tecnologia", "Inteligência artificial"], imagens={"og": "a/og.png"})
        art.id = b.salvar_artigo(art, AGORA.date())
        lido = b.artigo(art.id)
        assert lido.titulo == art.titulo and lido.tags == art.tags and lido.imagens == {"og": "a/og.png"}
        assert lido.criado_em == AGORA
        b.atualizar_imagens(art.id, {"og": "b/og.png"})
        assert b.artigo(art.id).imagens == {"og": "b/og.png"}
        assert b.artigos_no_dia(AGORA.date()) == 1


def test_banco_postagens():
    with Banco(":memory:") as b:
        art = artigo_exemplo()
        aid = b.salvar_artigo(art, AGORA.date())
        assert not b.ja_postado(aid, "automafantt")
        b.registrar_postagem(aid, "automafantt", "erro", "HTTP 500", AGORA)
        assert b.tentativas_postagem(aid, "automafantt") == 1 and not b.ja_postado(aid, "automafantt")
        b.registrar_postagem(aid, "automafantt", "ok", "1 post", AGORA)
        assert b.ja_postado(aid, "automafantt") and not b.ja_postado(aid, "meta")


def test_banco_uso_soma_por_dia():
    with Banco(":memory:") as b:
        b.registrar_uso(AGORA, AGORA.date(), "openai", "m", 100, 50, 0.01)
        b.registrar_uso(AGORA, AGORA.date(), "openai", "m", 10, 5, 0.002)
        b.registrar_uso(AGORA, AGORA.date() + timedelta(days=1), "openai", "m", 999, 999, 9)
        tokens, custo = b.uso_no_dia(AGORA.date())
        assert tokens == 165 and abs(custo - 0.012) < 1e-9
