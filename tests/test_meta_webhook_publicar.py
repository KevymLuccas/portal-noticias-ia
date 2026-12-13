import ftplib
import json
import subprocess
from urllib.parse import parse_qs

import httpx
import pytest
from conftest import artigo_exemplo

from portal_noticias_ia.config import MetaCfg, WebhookCfg
from portal_noticias_ia.publicar import ErroPublicarSite, comando_rsync, publicar_site
from portal_noticias_ia.redes import ErroPublicacao, Postagem
from portal_noticias_ia.redes.meta import PublicadorMeta
from portal_noticias_ia.redes.webhook import PublicadorWebhook

TOKEN = "EAAB-token-falso-de-teste"


@pytest.fixture
def postagem(tmp_path):
    img = tmp_path / "social.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nimagem")
    art = artigo_exemplo(imagens={"social_jpg": "assistente-de-voz/social.jpg", "og": "assistente-de-voz/og.png"})
    return Postagem(
        artigo=art, legenda="Legenda da matéria #IA", link="https://noticias.exemplo.com.br/noticia/a.html",
        imagem=img, imagem_url_publica="https://noticias.exemplo.com.br/imagens/assistente-de-voz/social.jpg",
    )


# ---- Meta Graph API ----------------------------------------------------------
class GraphFalsa:
    def __init__(self, status_seq=("IN_PROGRESS", "FINISHED"), erro_fb=False):
        self.pedidos: list[httpx.Request] = []
        self.status = list(status_seq)
        self.erro_fb = erro_fb

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        p = req.url.path
        if p.endswith("/123/photos"):
            if self.erro_fb:
                return httpx.Response(400, json={"error": {"message": "(#200) Permissions error", "code": 200}})
            return httpx.Response(200, json={"id": "foto1", "post_id": "123_999"})
        if p.endswith("/456/media"):
            return httpx.Response(200, json={"id": "cont1"})
        if p.endswith("/cont1"):
            return httpx.Response(200, json={"status_code": self.status.pop(0) if self.status else "FINISHED"})
        if p.endswith("/456/media_publish"):
            return httpx.Response(200, json={"id": "igpost1"})
        return httpx.Response(404, json={"error": {"message": "rota desconhecida"}})


def meta(api, **cfg):
    base = {"facebook_page_id": "123", "instagram_user_id": "456", "status_intervalo_segundos": 0}
    base.update(cfg)
    esperas = []
    pub = PublicadorMeta(MetaCfg(**base), token=TOKEN, http=httpx.Client(transport=httpx.MockTransport(api)),
                         dormir=esperas.append)
    return pub, esperas


def test_meta_publica_facebook_e_instagram(postagem):
    api = GraphFalsa()
    pub, esperas = meta(api)
    r = pub.publicar(postagem)
    assert r.ok, r.detalhe
    assert r.ids == ["facebook:123_999", "instagram:igpost1"]
    assert all(p.headers["Authorization"] == f"Bearer {TOKEN}" for p in api.pedidos)
    assert all("/v26.0/" in p.url.path for p in api.pedidos)
    fb = api.pedidos[0]
    assert b"Legenda da mat" in fb.content and b"imagem" in fb.content  # multipart com a foto
    criar = parse_qs(api.pedidos[1].content.decode())
    assert criar["image_url"] == [postagem.imagem_url_publica]
    assert criar["is_ai_generated"] == ["true"]
    assert criar["caption"] == ["Legenda da matéria #IA"]
    assert api.pedidos[2].url.params["fields"] == "status_code"
    assert len(esperas) == 1  # esperou uma vez enquanto IN_PROGRESS
    assert parse_qs(api.pedidos[-1].content.decode())["creation_id"] == ["cont1"]


def test_meta_instagram_exige_url_https(postagem):
    postagem.imagem_url_publica = "http://localhost/imagem.jpg"
    pub, _ = meta(GraphFalsa(), facebook_page_id="")
    r = pub.publicar(postagem)
    assert not r.ok and "https" in r.detalhe


def test_meta_container_com_erro(postagem):
    pub, _ = meta(GraphFalsa(status_seq=["ERROR"]), facebook_page_id="")
    r = pub.publicar(postagem)
    assert not r.ok and "ERROR" in r.detalhe


def test_meta_container_nunca_fica_pronto(postagem):
    pub, esperas = meta(GraphFalsa(status_seq=["IN_PROGRESS"] * 10), facebook_page_id="", status_tentativas=3)
    r = pub.publicar(postagem)
    assert not r.ok and "a tempo" in r.detalhe
    assert len(esperas) == 2


def test_meta_erro_do_facebook_nao_impede_instagram(postagem):
    pub, _ = meta(GraphFalsa(erro_fb=True))
    r = pub.publicar(postagem)
    assert not r.ok
    assert "Permissions error" in r.detalhe
    assert r.ids == ["instagram:igpost1"]


def test_meta_sem_token_ou_sem_ids():
    with pytest.raises(ErroPublicacao, match="META_ACCESS_TOKEN"):
        PublicadorMeta(MetaCfg(facebook_page_id="1"))
    with pytest.raises(ErroPublicacao, match="facebook_page_id"):
        PublicadorMeta(MetaCfg(), token="x")


def test_meta_sem_marcacao_ia_quando_desligada(postagem):
    api = GraphFalsa(status_seq=["FINISHED"])
    pub, _ = meta(api, facebook_page_id="", marcar_ia=False)
    assert pub.publicar(postagem).ok
    assert "is_ai_generated" not in parse_qs(api.pedidos[0].content.decode())


# ---- Webhook -------------------------------------------------------------------
def test_webhook_envia_payload_json(postagem, monkeypatch):
    monkeypatch.setenv("WEBHOOK_TOKEN", "tok-webhook-123")
    pedidos = []

    def responder(req):
        pedidos.append(req)
        return httpx.Response(202)

    cfg = WebhookCfg(url="https://hooks.example.com/portal", headers={"X-Origem": "portal"})
    pub = PublicadorWebhook(cfg, http=httpx.Client(transport=httpx.MockTransport(responder)),
                            url_site="https://noticias.exemplo.com.br")
    r = pub.publicar(postagem)
    assert r.ok
    corpo = json.loads(pedidos[0].content)
    assert corpo["evento"] == "artigo.publicado"
    assert corpo["url"] == postagem.link
    assert corpo["imagem_social_url"] == "https://noticias.exemplo.com.br/imagens/assistente-de-voz/social.jpg"
    assert corpo["fonte"] == {"nome": "Tecnologia Exemplo", "url": "https://fonte.example.com/noticia-1"}
    assert corpo["rotulo_ia"].startswith("Texto produzido com auxílio de IA")
    assert pedidos[0].headers["Authorization"] == "Bearer tok-webhook-123"
    assert pedidos[0].headers["X-Origem"] == "portal"


def test_webhook_5xx_repete_e_falha(postagem):
    pedidos = []

    def responder(req):
        pedidos.append(req)
        return httpx.Response(500, json={"message": "fora do ar"})

    pub = PublicadorWebhook(WebhookCfg(url="https://hooks.example.com/x"), dormir=lambda s: None,
                            http=httpx.Client(transport=httpx.MockTransport(responder)))
    r = pub.publicar(postagem)
    assert not r.ok and "fora do ar" in r.detalhe
    assert len(pedidos) == 3


def test_webhook_4xx_nao_repete(postagem):
    pedidos = []
    pub = PublicadorWebhook(WebhookCfg(url="https://hooks.example.com/x"),
                            http=httpx.Client(transport=httpx.MockTransport(lambda r: pedidos.append(r) or httpx.Response(404))))
    assert not pub.publicar(postagem).ok
    assert len(pedidos) == 1


def test_webhook_sem_url():
    with pytest.raises(ErroPublicacao):
        PublicadorWebhook(WebhookCfg())


# ---- Publicação do site ----------------------------------------------------------
@pytest.fixture
def site_gerado(cfg):
    saida = cfg.dir_saida
    (saida / "noticia").mkdir(parents=True)
    (saida / "index.html").write_text("<p>home</p>", encoding="utf-8")
    (saida / "noticia" / "a.html").write_text("<p>a</p>", encoding="utf-8")
    return cfg


def test_publicar_sem_destino(cfg):
    assert "nenhum destino" in publicar_site(cfg)


def test_publicar_pasta(site_gerado, tmp_path):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.pasta = "pasta", str(tmp_path / "www")
    assert "2 arquivo(s)" in publicar_site(cfg)
    assert (tmp_path / "www" / "noticia" / "a.html").read_text(encoding="utf-8") == "<p>a</p>"


def test_publicar_pasta_igual_a_saida_e_recusada(site_gerado):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.pasta = "pasta", "public"
    with pytest.raises(ErroPublicarSite, match="própria pasta"):
        publicar_site(cfg)


def test_publicar_rsync(site_gerado):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.rsync_destino = "rsync", "deploy@servidor:/var/www/portal"
    chamadas = []

    def executar(cmd, **kw):
        chamadas.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert "sincronizado" in publicar_site(cfg, executar=executar)
    assert chamadas[0][:3] == ["rsync", "-az", "--delete"]
    assert chamadas[0][-1] == "deploy@servidor:/var/www/portal"
    assert chamadas[0][-2].endswith("/public/")


def test_publicar_rsync_falha(site_gerado):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.rsync_destino = "rsync", "x:/y"
    with pytest.raises(ErroPublicarSite, match="código 23"):
        publicar_site(cfg, executar=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 23, "", "erro parcial"))


def test_comando_rsync_barra_final(tmp_path):
    assert comando_rsync(tmp_path, "d", ["-a"])[2].endswith("/")


class FTPFalso:
    def __init__(self):
        self.dirs, self.arquivos, self.fechado = set(), {}, False

    def mkd(self, caminho):
        if caminho in self.dirs:
            raise ftplib.error_perm("550 exists")
        self.dirs.add(caminho)

    def storbinary(self, cmd, fh):
        self.arquivos[cmd.removeprefix("STOR ")] = fh.read()

    def quit(self):
        self.fechado = True


def test_publicar_ftp(site_gerado):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.ftp_host, cfg.publicacao.ftp_diretorio = "ftp", "ftp.exemplo.com", "/public_html"
    ftp = FTPFalso()
    msg = publicar_site(cfg, fabrica_ftp=lambda: ftp)
    assert "2 arquivo(s)" in msg
    assert set(ftp.arquivos) == {"/public_html/index.html", "/public_html/noticia/a.html"}
    assert "/public_html/noticia" in ftp.dirs and ftp.fechado


def test_publicar_ftp_sem_senha(site_gerado):
    cfg = site_gerado
    cfg.publicacao.destino, cfg.publicacao.ftp_host, cfg.publicacao.ftp_usuario = "ftp", "ftp.ex.com", "user"
    with pytest.raises(ErroPublicarSite, match="FTP_SENHA"):
        publicar_site(cfg)
