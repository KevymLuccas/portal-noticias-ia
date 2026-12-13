import argparse
from datetime import timedelta

import httpx
import pytest
from conftest import AGORA, FEEDS, ProvedorFalso, artigo_exemplo
from test_automafantt import CHAVE, ApiFalsa

from portal_noticias_ia import cli
from portal_noticias_ia.banco import Banco
from portal_noticias_ia.ia import ProvedorDemo
from portal_noticias_ia.modelos_dados import ItemFeed
from portal_noticias_ia.pipeline import Pipeline, selecionar_balanceado
from portal_noticias_ia.redes import Publicador, ResultadoPostagem
from portal_noticias_ia.redes.automafantt import ClienteAutomaFantt, ErroAutomaFantt


class PublicadorFalso(Publicador):
    nome = "falso"

    def __init__(self, resultados=None):
        self.recebidas = []
        self.resultados = list(resultados or [])

    def publicar(self, postagem):
        self.recebidas.append(postagem)
        r = self.resultados.pop(0) if self.resultados else ResultadoPostagem(True, "ok", ["id1"])
        if isinstance(r, Exception):
            raise r
        return r


def _itens(cats):
    return [ItemFeed(url=f"u{i}", titulo=f"t{i}", resumo="", categoria=c, fonte="f") for i, c in enumerate(cats)]


def test_selecionar_balanceado_alterna_categorias():
    itens = _itens(["a", "a", "a", "b", "c", "c"])
    escolhidos = selecionar_balanceado(itens, 4)
    assert [i.categoria for i in escolhidos] == ["a", "b", "c", "a"]
    assert len(selecionar_balanceado(itens, 50)) == 6


def test_simulacao_nao_publica_nem_posta(fazer_cfg, tmp_path):
    cfg = fazer_cfg(redes={"ativas": ["automafantt", "meta"]}, publicacao={"destino": "pasta", "pasta": "www"},
                    ia={"provedor": "openai"})
    pub = PublicadorFalso()
    rel = Pipeline(cfg, simular=True, publicadores={"automafantt": pub}, agora=lambda: AGORA).rodar()
    assert rel.simulacao and len(rel.escritos) == 18 and not rel.erros
    assert pub.recebidas == []  # nada é enviado de verdade
    assert {s for _, _, s, _ in rel.postagens} == {"simulado"}
    assert len(rel.postagens) == 2 * 10  # max_por_execucao por rede
    assert not (tmp_path / "www").exists()
    assert (tmp_path / "data" / "simulacao" / "public" / "index.html").exists()
    assert not (tmp_path / "public").exists()
    assert "(SIMULAÇÃO)" in rel.resumo()


def test_redes_postam_registram_e_nao_repetem(fazer_cfg):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 3}, redes={"ativas": ["automafantt"], "espacamento_minutos": 30})
    pub = PublicadorFalso()
    p = Pipeline(cfg, publicadores={"automafantt": pub}, agora=lambda: AGORA)
    rel = p.rodar(publicar=False)
    assert [s for _, _, s, _ in rel.postagens] == ["ok"] * 3
    agendas = [x.agendar_para for x in pub.recebidas]
    assert agendas == [None, AGORA + timedelta(minutes=30), AGORA + timedelta(minutes=60)]
    primeira = pub.recebidas[0]
    assert primeira.imagem.exists() and primeira.imagem.name == "social.png"
    assert primeira.link.startswith("https://noticias.exemplo.com.br/noticia/")
    assert f"Leia: {primeira.link}" in primeira.legenda
    assert "Texto produzido com auxílio de IA a partir de" in primeira.legenda
    assert primeira.imagem_url_publica.endswith("/social.jpg")
    # Segunda execução: nada novo para postar.
    rel2 = Pipeline(cfg, publicadores={"automafantt": pub}, agora=lambda: AGORA).rodar(coletar_feeds=False, escrever=False, publicar=False)
    assert rel2.postagens == [] and len(pub.recebidas) == 3


def test_redes_pulado_interrompe_sem_registrar(fazer_cfg):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 3}, redes={"ativas": ["automafantt"]})
    pub = PublicadorFalso([ResultadoPostagem(False, "canPublish=false", pulado=True)])
    rel = Pipeline(cfg, publicadores={"automafantt": pub}, agora=lambda: AGORA).rodar(publicar=False)
    assert rel.postagens == [("automafantt", rel.postagens[0][1], "pulado", "canPublish=false")]
    with Banco(cfg.arquivo_banco) as b:
        assert all(b.tentativas_postagem(a.id, "automafantt") == 0 for a in b.artigos())


def test_redes_401_para_de_tentar(fazer_cfg):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 3}, redes={"ativas": ["automafantt"]})
    pub = PublicadorFalso([ErroAutomaFantt("HTTP 401: Invalid API key", 401)])
    rel = Pipeline(cfg, publicadores={"automafantt": pub}, agora=lambda: AGORA).rodar(publicar=False)
    assert len(pub.recebidas) == 1 and rel.postagens[0][2] == "erro"


def test_redes_ignoram_materias_antigas(fazer_cfg):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 2}, redes={"ativas": ["automafantt"]})
    Pipeline(cfg, agora=lambda: AGORA).rodar(publicar=False, redes=False)
    pub = PublicadorFalso()
    Pipeline(cfg, publicadores={"automafantt": pub}, agora=lambda: AGORA + timedelta(days=3)).rodar(
        coletar_feeds=False, escrever=False, publicar=False)
    assert pub.recebidas == []


def test_limite_diario_de_materias(fazer_cfg):
    cfg = fazer_cfg(limites={"artigos_por_dia": 4})
    rel = Pipeline(cfg, agora=lambda: AGORA).rodar(publicar=False, redes=False)
    assert len(rel.escritos) == 4
    rel2 = Pipeline(cfg, agora=lambda: AGORA).rodar(publicar=False, redes=False)
    assert rel2.escritos == [] and "limite diário" in rel2.limite


def test_rejeicao_por_copia_marca_item(fazer_cfg):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 1})
    prov = ProvedorFalso(["não é json"])
    rel = Pipeline(cfg, provedor=prov, agora=lambda: AGORA, dormir=lambda s: None).rodar(publicar=False, redes=False)
    assert rel.escritos == [] and len(rel.rejeitados) == 1
    with Banco(cfg.arquivo_banco) as b:
        assert b.contar_itens()["rejeitado"] == 1


def test_sem_chave_da_ia_vira_erro_no_relatorio(fazer_cfg):
    cfg = fazer_cfg(ia={"provedor": "anthropic"})
    rel = Pipeline(cfg, agora=lambda: AGORA).rodar(publicar=False, redes=False)
    assert rel.escritos == [] and "ANTHROPIC_API_KEY" in rel.erros[0]


def test_pipeline_publica_site_na_pasta(fazer_cfg, tmp_path):
    cfg = fazer_cfg(redacao={"artigos_por_execucao": 2}, publicacao={"destino": "pasta", "pasta": "www"})
    rel = Pipeline(cfg, provedor=ProvedorDemo(), agora=lambda: AGORA).rodar(redes=False)
    assert "copiados" in rel.publicacao
    assert (tmp_path / "www" / "index.html").exists()


def test_montar_postagem_sem_link(fazer_cfg):
    cfg = fazer_cfg(redes={"incluir_link": False})
    art = artigo_exemplo(imagens={"social": "a/social.png", "social_jpg": "a/social.jpg"})
    p = Pipeline(cfg).montar_postagem(art)
    assert "Leia:" not in p.legenda and p.legenda.endswith("a partir de Tecnologia Exemplo.")
    assert p.imagem_url_publica == "https://noticias.exemplo.com.br/imagens/a/social.jpg"


# ---- CLI ---------------------------------------------------------------------
@pytest.fixture
def arquivo_config(tmp_path):
    texto = (FEEDS.parent.parent / "config.demo.toml").read_text(encoding="utf-8")
    texto = texto.replace('url = "examples/feeds/', f'url = "{FEEDS.as_posix()}/')
    texto = texto.replace("artigos_por_execucao = 18", "artigos_por_execucao = 3")
    arq = tmp_path / "config.toml"
    arq.write_text(texto, encoding="utf-8")
    return arq


def test_cli_iniciar(tmp_path, capsys):
    assert cli.main(["iniciar", "--pasta", str(tmp_path / "novo")]) == 0
    assert (tmp_path / "novo" / "config.toml").exists() and (tmp_path / "novo" / ".env.example").exists()
    assert cli.main(["iniciar", "--pasta", str(tmp_path / "novo")]) == 0
    assert "já existe" in capsys.readouterr().out


def test_cli_rodar_demo_e_status(arquivo_config, capsys):
    assert cli.main(["rodar", "-c", str(arquivo_config), "--sem-redes"]) == 0
    saida = capsys.readouterr().out
    assert "Matérias escritas: 3" in saida
    assert (arquivo_config.parent / "public" / "index.html").exists()
    assert cli.main(["status", "-c", str(arquivo_config)]) == 0
    assert "Matérias hoje: 3/100" in capsys.readouterr().out
    assert cli.main(["site", "-c", str(arquivo_config)]) == 0


def test_cli_rodar_simular_com_max(arquivo_config, capsys):
    assert cli.main(["rodar", "-c", str(arquivo_config), "--simular", "--max", "1"]) == 0
    assert "SIMULAÇÃO" in capsys.readouterr().out
    assert (arquivo_config.parent / "data" / "demo" / "simulacao" / "public" / "index.html").exists()


def test_cli_coletar_mostra_tabela(arquivo_config, capsys):
    assert cli.main(["coletar", "-c", str(arquivo_config), "--simular"]) == 0
    saida = capsys.readouterr().out
    assert "Tecnologia" in saida and "Ciência" in saida


def test_cli_coletar_falha_se_categoria_vazia(arquivo_config, capsys):
    texto = arquivo_config.read_text(encoding="utf-8").replace("ciencia.xml", "nao-existe.xml")
    arquivo_config.write_text(texto, encoding="utf-8")
    assert cli.main(["coletar", "-c", str(arquivo_config)]) == 1
    assert "nenhuma notícia lida em: Ciência" in capsys.readouterr().out


def test_cli_verificar(arquivo_config, capsys):
    assert cli.main(["verificar", "-c", str(arquivo_config)]) == 0
    texto = arquivo_config.read_text(encoding="utf-8").replace('provedor = "demo"', 'provedor = "gemini"')
    arquivo_config.write_text(texto, encoding="utf-8")
    assert cli.main(["verificar", "-c", str(arquivo_config)]) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().out


def test_cli_config_inexistente(tmp_path, capsys):
    assert cli.main(["rodar", "-c", str(tmp_path / "nada.toml")]) == 2
    assert "não encontrado" in capsys.readouterr().err


def test_cli_sem_comando_mostra_ajuda(capsys):
    assert cli.main([]) == 0
    assert "portal-ia" in capsys.readouterr().out


def test_cli_contas_com_api_falsa(arquivo_config, monkeypatch, capsys):
    monkeypatch.setenv("AUTOMAFANTT_API_KEY", CHAVE)
    api = ApiFalsa()

    class ClienteComApiFalsa(ClienteAutomaFantt):
        def __init__(self, **kw):
            super().__init__(http=httpx.Client(transport=httpx.MockTransport(api)), **kw)

    monkeypatch.setattr("portal_noticias_ia.redes.automafantt.ClienteAutomaFantt", ClienteComApiFalsa)
    assert cli.main(["contas", "-c", str(arquivo_config)]) == 0
    saida = capsys.readouterr().out
    assert "acc_ig_1" in saida and "instagram" in saida and "portal.ia" in saida
    assert 'account_ids = ["acc_ig_1", "acc_fb_2"]' in saida
    assert [p.url.path for p in api.pedidos] == ["/api/v1/verify", "/api/v1/accounts"]


def test_cli_contas_sem_chave(arquivo_config, capsys):
    assert cli.main(["contas", "-c", str(arquivo_config)]) == 1
    assert "AUTOMAFANTT_API_KEY" in capsys.readouterr().err


def test_cli_agendar_repete_e_sobrevive_a_erros(arquivo_config, monkeypatch):
    execucoes = []

    class PipelineFalso:
        def __init__(self, cfg, simular=False):
            pass

        def rodar(self, **kw):
            execucoes.append(kw)
            if len(execucoes) == 1:
                raise RuntimeError("falha temporária")
            from portal_noticias_ia.pipeline import Relatorio
            return Relatorio()

    monkeypatch.setattr("portal_noticias_ia.pipeline.Pipeline", PipelineFalso)
    esperas = []
    args = argparse.Namespace(config=str(arquivo_config), a_cada=15, vezes=3, simular=False, sem_publicar=True,
                              sem_redes=False, max=None)
    assert cli.cmd_agendar(args, dormir=esperas.append) == 0
    assert len(execucoes) == 3 and esperas == [900, 900]
    assert execucoes[0] == {"publicar": False, "redes": True}
