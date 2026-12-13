import logging
import os
from datetime import datetime, timezone

import httpx
import pytest
from conftest import RAIZ

from portal_noticias_ia.config import (
    MODELOS_PADRAO,
    Config,
    ErroConfig,
    carregar_config,
    chave_api,
)
from portal_noticias_ia.util import ErroTransitorio, FiltroSegredos, com_retentativas, dia_local, mascarar

MODELOS = RAIZ / "src" / "portal_noticias_ia" / "modelos"


def test_config_padrao_usa_demo_e_url_sem_barra(cfg):
    assert cfg.ia.provedor == "demo"
    assert cfg.site.url == "https://noticias.exemplo.com.br"
    assert [c.slug for c in cfg.categorias] == ["tecnologia", "economia", "ciencia"]


def test_config_rejeita_chave_desconhecida():
    with pytest.raises(Exception):
        Config.model_validate({"site": {"nome": "x", "chave_errada": 1}})


def test_config_rejeita_rede_desconhecida():
    with pytest.raises(Exception, match="rede desconhecida"):
        Config.model_validate({"redes": {"ativas": ["orkut"]}})


def test_config_rejeita_categorias_duplicadas():
    with pytest.raises(Exception, match="mesmo slug"):
        Config.model_validate({"categorias": [{"nome": "Ciência"}, {"nome": "ciencia"}]})


def test_feeds_podem_ser_texto_simples():
    cfg = Config.model_validate({"categorias": [{"nome": "Brasil", "feeds": ["https://a.example/rss"]}]})
    assert cfg.categorias[0].feeds[0].url == "https://a.example/rss"


def test_modelo_efetivo_padrao_e_personalizado():
    cfg = Config.model_validate({"ia": {"provedor": "anthropic"}})
    assert cfg.ia.modelo_efetivo() == "claude-sonnet-5-5" == MODELOS_PADRAO["anthropic"]
    cfg = Config.model_validate({"ia": {"provedor": "gemini", "modelo": "gemini-x"}})
    assert cfg.ia.modelo_efetivo() == "gemini-x"
    assert cfg.ia.modelo_efetivo("muse") == "muse-spark-1.3"


def test_chave_api_vem_do_ambiente(monkeypatch):
    assert chave_api("openai") is None
    monkeypatch.setenv("MODEL_API_KEY", "  chave-muse  ")
    assert chave_api("muse") == "chave-muse"
    monkeypatch.setenv("MUSE_API_KEY", "preferida")
    assert chave_api("muse") == "preferida"


def test_modo_simulacao_separa_dados_e_desliga_publicacao(fazer_cfg, tmp_path):
    cfg = fazer_cfg(publicacao={"destino": "pasta", "pasta": "destino"})
    sim = cfg.modo_simulacao()
    assert sim.publicacao.destino == ""
    assert sim.dir_dados == tmp_path / "data" / "simulacao"
    assert sim.dir_saida == tmp_path / "data" / "simulacao" / "public"
    assert cfg.publicacao.destino == "pasta"  # original intacto


def test_carregar_config_arquivo_inexistente(tmp_path):
    with pytest.raises(ErroConfig, match="não encontrado"):
        carregar_config(tmp_path / "nao-existe.toml")


def test_carregar_config_toml_invalido(tmp_path):
    arq = tmp_path / "config.toml"
    arq.write_text("[site\nnome=", encoding="utf-8")
    with pytest.raises(ErroConfig, match="TOML inválido"):
        carregar_config(arq)


def test_carregar_config_le_env_ao_lado(tmp_path):
    (tmp_path / "config.toml").write_text('[ia]\nprovedor = "openai"\n', encoding="utf-8")
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-teste-local\n", encoding="utf-8")
    try:
        cfg = carregar_config(tmp_path / "config.toml")
        assert cfg.base_dir == tmp_path.resolve()
        assert chave_api("openai") == "sk-teste-local"
    finally:
        os.environ.pop("OPENAI_API_KEY", None)


@pytest.mark.parametrize("nome", ["config.toml", "config.demo.toml"])
def test_configs_do_repositorio_sao_validas(nome):
    cfg = carregar_config(RAIZ / nome, carregar_env=False)
    assert len(cfg.categorias) == 3
    assert all(c.feeds for c in cfg.categorias)
    assert cfg.ia.provedor == "demo"


def test_modelos_do_pacote_iguais_aos_da_raiz():
    assert (MODELOS / "config.toml").read_text(encoding="utf-8") == (RAIZ / "config.toml").read_text(encoding="utf-8")
    assert (MODELOS / "env.example").read_text(encoding="utf-8") == (RAIZ / ".env.example").read_text(encoding="utf-8")


def test_env_example_nao_tem_valores():
    for linha in (RAIZ / ".env.example").read_text(encoding="utf-8").splitlines():
        if linha.strip() and not linha.startswith("#"):
            nome, _, valor = linha.partition("=")
            assert valor.strip() == "", f"{nome} deveria estar vazio"


def test_retentativas_com_backoff():
    chamadas, esperas = [], []

    def instavel():
        chamadas.append(1)
        if len(chamadas) < 3:
            raise ErroTransitorio("503")
        return "ok"

    assert com_retentativas(instavel, tentativas=3, base=1.0, dormir=esperas.append) == "ok"
    assert len(chamadas) == 3
    assert len(esperas) == 2 and esperas[1] > esperas[0]


def test_retentativas_desiste_e_repassa_erro():
    def sempre_falha():
        raise httpx.ConnectError("sem rede")

    with pytest.raises(httpx.ConnectError):
        com_retentativas(sempre_falha, tentativas=2, dormir=lambda s: None)


def test_retentativas_nao_repete_erro_definitivo():
    chamadas = []

    def falha():
        chamadas.append(1)
        raise ValueError("definitivo")

    with pytest.raises(ValueError):
        com_retentativas(falha, tentativas=5, dormir=lambda s: None)
    assert len(chamadas) == 1


def test_mascarar_remove_segredos():
    texto = "Authorization: Bearer abcdefgh12345 url?access_token=XYZ123&x=1 chave sk-secreta-123"
    limpo = mascarar(texto, ["sk-secreta-123"])
    assert "abcdefgh12345" not in limpo and "XYZ123" not in limpo and "sk-secreta-123" not in limpo


def test_filtro_de_log_nao_vaza_chave(monkeypatch, caplog):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-chave-super-secreta")
    logger = logging.getLogger("teste.segredos")
    logger.addFilter(FiltroSegredos())
    with caplog.at_level(logging.INFO, logger="teste.segredos"):
        logger.info("usando a chave %s", "AIza-chave-super-secreta")
    assert "AIza-chave-super-secreta" not in caplog.text
    assert "***" in caplog.text


def test_dia_local_respeita_fuso():
    momento = datetime(2026, 12, 13, 1, 30, tzinfo=timezone.utc)  # 22:30 do dia 12 em São Paulo
    assert dia_local(momento, "America/Sao_Paulo").day == 12
