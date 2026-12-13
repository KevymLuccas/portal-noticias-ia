"""AutomaFantt: somente mocks (httpx.MockTransport). Nenhuma chamada à API real."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from conftest import artigo_exemplo

from portal_noticias_ia.config import AutomaFanttCfg
from portal_noticias_ia.redes import Postagem, criar_publicador
from portal_noticias_ia.redes.automafantt import (
    ClienteAutomaFantt,
    ErroAutomaFantt,
    PublicadorAutomaFantt,
    nome_conta,
    rede_conta,
)

BASE = "https://automafantt.com.br/api/v1"
CHAVE = "af_test_chave_falsa_123"
UPLOAD = "https://storage.example.com/upload/abc?assinatura=xyz"


class ApiFalsa:
    """Simula o AutomaFantt e registra cada requisição recebida."""

    def __init__(self, verify=None, posts_status=201, posts_corpo=None, upload_status=200, accounts=None):
        self.pedidos: list[httpx.Request] = []
        self.verify = verify if verify is not None else {"ok": True, "canPublish": True, "plan": "pro"}
        self.posts_status = posts_status
        self.posts_corpo = posts_corpo if posts_corpo is not None else {"ok": True, "posts": [{"id": "p1"}, {"id": "p2"}]}
        self.upload_status = upload_status
        self.accounts = accounts if accounts is not None else [
            {"id": "acc_ig_1", "platform": "instagram", "username": "portal.ia"},
            {"id": "acc_fb_2", "network": "facebook", "name": "Portal IA"},
        ]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        url = str(req.url)
        if url.startswith(UPLOAD.split("?")[0]):
            return httpx.Response(self.upload_status)
        if req.headers.get("Authorization") != f"Bearer {CHAVE}":
            return httpx.Response(401, json={"error": "Invalid API key"})
        caminho = req.url.path.removeprefix("/api/v1")
        if req.method == "GET" and caminho == "/verify":
            return httpx.Response(200, json=self.verify)
        if req.method == "GET" and caminho == "/accounts":
            return httpx.Response(200, json={"accounts": self.accounts})
        if req.method == "POST" and caminho == "/media/upload-url":
            return httpx.Response(200, json={"mediaId": "med_1", "uploadUrl": UPLOAD})
        if req.method == "POST" and caminho == "/posts":
            return httpx.Response(self.posts_status, json=self.posts_corpo)
        return httpx.Response(404, json={"error": "not found"})

    def do_tipo(self, metodo, sufixo):
        return [p for p in self.pedidos if p.method == metodo and p.url.path.endswith(sufixo)]


def cliente(api: ApiFalsa, chave: str = CHAVE) -> ClienteAutomaFantt:
    return ClienteAutomaFantt(chave=chave, base_url=BASE, http=httpx.Client(transport=httpx.MockTransport(api)),
                              dormir=lambda s: None)


@pytest.fixture
def postagem(tmp_path):
    img = tmp_path / "social.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    return Postagem(artigo=artigo_exemplo(), legenda="Legenda #Tecnologia", link="https://ex.com/noticia/a.html", imagem=img)


def test_verify_envia_bearer():
    api = ApiFalsa()
    assert cliente(api).verificar()["canPublish"] is True
    assert api.pedidos[0].headers["Authorization"] == f"Bearer {CHAVE}"
    assert str(api.pedidos[0].url) == f"{BASE}/verify"


def test_accounts_lista_contas():
    contas = cliente(ApiFalsa()).contas()
    assert [c["id"] for c in contas] == ["acc_ig_1", "acc_fb_2"]
    assert nome_conta(contas[0]) == "portal.ia" and rede_conta(contas[0]) == "instagram"
    assert nome_conta(contas[1]) == "Portal IA" and rede_conta(contas[1]) == "facebook"


def test_upload_url_e_put_com_mesmo_content_type(postagem):
    api = ApiFalsa()
    media_id = cliente(api).enviar_midia(postagem.imagem, "image/png")
    assert media_id == "med_1"
    pedido = json.loads(api.do_tipo("POST", "/media/upload-url")[0].content)
    assert pedido == {"filename": "social.png", "contentType": "image/png", "size": postagem.imagem.stat().st_size}
    put = api.do_tipo("PUT", "/upload/abc")[0]
    assert put.headers["Content-Type"] == "image/png"
    assert put.content == postagem.imagem.read_bytes()
    assert "Authorization" not in put.headers  # a chave nunca vai para a URL pré-assinada


def test_put_recusado_gera_erro(postagem):
    with pytest.raises(ErroAutomaFantt, match="upload da mídia recusado"):
        cliente(ApiFalsa(upload_status=403)).enviar_midia(postagem.imagem, "image/png")


def test_posts_201_ok():
    api = ApiFalsa()
    dados = cliente(api).criar_post("med_1", ["acc_ig_1"], caption="Oi", title="T", tags=["a"])
    assert dados["ok"] is True
    corpo = json.loads(api.do_tipo("POST", "/posts")[0].content)
    assert corpo == {"mediaId": "med_1", "accountIds": ["acc_ig_1"], "type": "normal", "caption": "Oi", "title": "T", "tags": ["a"]}


def test_posts_400_usa_campo_error():
    api = ApiFalsa(posts_status=400, posts_corpo={"ok": False, "error": "accountIds inválidos"})
    with pytest.raises(ErroAutomaFantt, match="accountIds inválidos") as exc:
        cliente(api).criar_post("med_1", ["x"])
    assert exc.value.status == 400


def test_posts_401_chave_errada():
    with pytest.raises(ErroAutomaFantt, match="AUTOMAFANTT_API_KEY") as exc:
        cliente(ApiFalsa(), chave="chave-errada").criar_post("med_1", ["x"])
    assert exc.value.status == 401


def test_posts_201_sem_ok_e_erro():
    api = ApiFalsa(posts_corpo={"ok": False, "error": "limite do plano"})
    with pytest.raises(ErroAutomaFantt, match="limite do plano"):
        cliente(api).criar_post("med_1", ["x"])


def test_5xx_e_repetido_com_backoff():
    respostas = iter([httpx.Response(502), httpx.Response(200, json={"canPublish": True})])
    cli = ClienteAutomaFantt(chave=CHAVE, base_url=BASE, dormir=lambda s: None,
                             http=httpx.Client(transport=httpx.MockTransport(lambda r: next(respostas))))
    assert cli.verificar()["canPublish"] is True


def test_scheduled_at_em_utc_com_z():
    api = ApiFalsa()
    quando = datetime(2026, 12, 12, 18, 30, tzinfo=timezone(timedelta(hours=-3)))
    cliente(api).criar_post("med_1", ["acc"], scheduled_at=quando)
    corpo = json.loads(api.do_tipo("POST", "/posts")[0].content)
    assert corpo["scheduledAt"] == "2026-12-12T21:30:00Z"


def test_sem_chave_erro_claro():
    with pytest.raises(ErroAutomaFantt, match="AUTOMAFANTT_API_KEY"):
        ClienteAutomaFantt(base_url=BASE)


def test_publicador_fluxo_completo(postagem):
    api = ApiFalsa()
    pub = PublicadorAutomaFantt(AutomaFanttCfg(account_ids=["acc_ig_1", "acc_fb_2"]), cliente(api))
    r = pub.publicar(postagem)
    assert r.ok and r.ids == ["p1", "p2"]
    ordem = [(p.method, p.url.path.removeprefix("/api/v1")) for p in api.pedidos]
    assert ordem == [("GET", "/verify"), ("POST", "/media/upload-url"), ("PUT", "/upload/abc"), ("POST", "/posts")]
    corpo = json.loads(api.pedidos[-1].content)
    assert corpo["accountIds"] == ["acc_ig_1", "acc_fb_2"]
    assert corpo["caption"] == "Legenda #Tecnologia"
    assert corpo["title"] == postagem.artigo.titulo and corpo["description"] == postagem.artigo.subtitulo
    # verify é feito uma vez só por execução
    pub.publicar(postagem)
    assert len(api.do_tipo("GET", "/verify")) == 1


def test_publicador_can_publish_false_pula(postagem, caplog):
    api = ApiFalsa(verify={"canPublish": False, "reason": "plano expirado"})
    pub = PublicadorAutomaFantt(AutomaFanttCfg(account_ids=["acc"]), cliente(api))
    r = pub.publicar(postagem)
    assert r.pulado and not r.ok and "plano expirado" in r.detalhe
    assert not api.do_tipo("POST", "/posts") and not api.do_tipo("POST", "/media/upload-url")
    assert "canPublish=false" in caplog.text


def test_publicador_sem_account_ids_pula_sem_chamar_api(postagem):
    api = ApiFalsa()
    r = PublicadorAutomaFantt(AutomaFanttCfg(), cliente(api)).publicar(postagem)
    assert r.pulado and "account_ids" in r.detalhe
    assert api.pedidos == []


def test_publicador_agendamento(postagem):
    api = ApiFalsa()
    postagem.agendar_para = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)
    r = PublicadorAutomaFantt(AutomaFanttCfg(account_ids=["a"]), cliente(api)).publicar(postagem)
    assert "agendado para 2026-12-12T20:00:00Z" in r.detalhe


def test_criar_publicador_sem_chave_falha(cfg):
    from portal_noticias_ia.redes import ErroPublicacao

    with pytest.raises(ErroPublicacao, match="AUTOMAFANTT_API_KEY"):
        criar_publicador("automafantt", cfg)
