import json
from types import SimpleNamespace

import pytest
from conftest import AGORA, ProvedorFalso, saida_valida

from portal_noticias_ia.banco import Banco
from portal_noticias_ia.ia import ErroIA, ProvedorDemo, criar_provedor
from portal_noticias_ia.ia.anthropic_ia import ProvedorAnthropic
from portal_noticias_ia.ia.gemini_ia import ProvedorGemini
from portal_noticias_ia.ia.openai_ia import ProvedorMuse, ProvedorOpenAI
from portal_noticias_ia.redacao import (
    ErroRedacao,
    LimiteAtingido,
    Redator,
    extrair_json,
    montar_prompt,
    sistema_prompt,
)
from portal_noticias_ia.texto import copia_excessiva


@pytest.fixture
def banco():
    with Banco(":memory:") as b:
        yield b


def redator(cfg, provedor, banco):
    return Redator(cfg, provedor, banco, AGORA.date(), lambda: AGORA, dormir=lambda s: None)


# ---- prompt e JSON ---------------------------------------------------------
def test_prompt_tem_regras_e_dados(cfg, item):
    sistema = sistema_prompt(cfg, item.fonte)
    assert "português do Brasil" in sistema and "Nunca copie" in sistema and item.fonte in sistema
    prompt = montar_prompt(item, cfg, "texto da página")
    dados = json.loads(prompt.split("<dados>")[1].split("</dados>")[0])
    assert dados["titulo_original"] == item.titulo
    assert dados["categorias_permitidas"] == ["Tecnologia", "Economia", "Ciência"]
    assert "texto da página" in prompt


def test_extrair_json_aceita_bloco_de_codigo_e_texto_ao_redor():
    assert extrair_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extrair_json('Claro! Aqui está: {"a": 2} Espero ter ajudado.') == {"a": 2}


def test_extrair_json_invalido():
    with pytest.raises(ErroRedacao):
        extrair_json("sem json nenhum")
    with pytest.raises(ErroRedacao):
        extrair_json("[1, 2]")


# ---- redator ---------------------------------------------------------------
def test_redator_gera_artigo_valido(cfg, item, banco):
    prov = ProvedorFalso([saida_valida()])
    art = redator(cfg, prov, banco).escrever(item)
    assert art.titulo.startswith("Assistente de voz")
    assert art.slug == "assistente-de-voz-brasileiro-passa-a-funcionar-mesmo-sem-conexao"
    assert art.categoria == "tecnologia"
    assert art.fonte_url == item.url and art.fonte_nome == item.fonte
    assert art.rotulo_ia == "Texto produzido com auxílio de IA a partir de Tecnologia Exemplo"
    assert art.tags[0].lower() == "tecnologia"
    assert "Conectividade" in art.tags  # o "#" é removido
    assert art.tokens_entrada == 1000 and art.tokens_saida == 500
    assert banco.uso_no_dia(AGORA.date())[0] == 1500


def test_redator_rejeita_copia_e_tenta_de_novo(cfg, item, banco):
    copiado = saida_valida(corpo_markdown="\n\n".join([
        item.resumo,  # cópia literal do resumo (muito mais que 25 palavras)
        "Segundo parágrafo original escrito pela redação.",
        "Terceiro parágrafo original escrito pela redação.",
    ]))
    prov = ProvedorFalso([copiado, saida_valida()])
    art = redator(cfg, prov, banco).escrever(item)
    assert len(prov.chamadas) == 2
    assert "repetiu literalmente" in prov.chamadas[1][1]
    assert not copia_excessiva(art.corpo_md, item.resumo, 25)[0]


def test_redator_desiste_quando_copia_sempre(cfg, item, banco):
    copiado = saida_valida(corpo_markdown="\n\n".join([item.resumo, "Parágrafo dois.", "Parágrafo três."]))
    with pytest.raises(ErroRedacao, match="cópia de"):
        redator(cfg, ProvedorFalso([copiado]), banco).escrever(item)


def test_redator_limite_de_copia_configuravel(fazer_cfg, item, banco):
    cfg = fazer_cfg(redacao={"max_palavras_copiadas": 200})
    copiado = saida_valida(corpo_markdown="\n\n".join([item.resumo, "Parágrafo dois.", "Parágrafo três."]))
    assert redator(cfg, ProvedorFalso([copiado]), banco).escrever(item)


def test_redator_json_invalido_pede_formato_de_novo(cfg, item, banco):
    prov = ProvedorFalso(["isto não é JSON", saida_valida()])
    art = redator(cfg, prov, banco).escrever(item)
    assert art.titulo
    assert "não seguiu o formato" in prov.chamadas[1][1]


def test_redator_poucos_paragrafos_rejeitado(cfg, item, banco):
    curto = saida_valida(corpo_markdown="Um único parágrafo. " * 20)
    with pytest.raises(ErroRedacao, match="parágrafo"):
        redator(cfg, ProvedorFalso([curto]), banco).escrever(item)


def test_redator_corta_paragrafos_excedentes(cfg, item, banco):
    longo = saida_valida(corpo_markdown="\n\n".join(f"Parágrafo número {i} com texto próprio." for i in range(9)))
    art = redator(cfg, ProvedorFalso([longo]), banco).escrever(item)
    assert len(art.corpo_md.split("\n\n")) == 6


def test_redator_categoria_invalida_usa_a_do_item(cfg, item, banco):
    art = redator(cfg, ProvedorFalso([saida_valida(categoria="Esportes")]), banco).escrever(item)
    assert art.categoria == "tecnologia"


def test_redator_mapeia_categoria_com_acento(cfg, item, banco):
    art = redator(cfg, ProvedorFalso([saida_valida(categoria="ciência")]), banco).escrever(item)
    assert art.categoria == "ciencia"


def test_redator_legenda_sem_hashtag_recebe_hashtags(cfg, item, banco):
    art = redator(cfg, ProvedorFalso([saida_valida(legenda_social="Legenda sem marcação")]), banco).escrever(item)
    assert "#Tecnologia" in art.legenda


def test_slug_unico(cfg, item, banco):
    a1 = redator(cfg, ProvedorFalso([saida_valida()]), banco).escrever(item)
    banco.salvar_artigo(a1, AGORA.date())
    a2 = redator(cfg, ProvedorFalso([saida_valida()]), banco).escrever(item)
    assert a2.slug == a1.slug + "-2"


def test_limite_de_tokens(fazer_cfg, item, banco):
    cfg = fazer_cfg(limites={"tokens_por_dia": 1000})
    banco.registrar_uso(AGORA, AGORA.date(), "falso", "x", 900, 200, 0.0)
    with pytest.raises(LimiteAtingido, match="tokens"):
        redator(cfg, ProvedorFalso([saida_valida()]), banco).escrever(item)


def test_limite_de_custo(fazer_cfg, item, banco):
    cfg = fazer_cfg(ia={"preco_entrada_por_milhao": 1000.0, "preco_saida_por_milhao": 1000.0},
                    limites={"custo_maximo_dia_usd": 1.0})
    r = redator(cfg, ProvedorFalso([saida_valida()]), banco)
    r.escrever(item)  # 1500 tokens * US$1000/M = US$1,50 -> estoura para a próxima
    assert banco.uso_no_dia(AGORA.date())[1] == pytest.approx(1.5)
    with pytest.raises(LimiteAtingido, match="custo"):
        r.escrever(item)


def test_erro_transitorio_da_ia_e_repetido(cfg, item, banco):
    class Sobrecarga(Exception):
        status_code = 529

    prov = ProvedorFalso([Sobrecarga("ocupado"), saida_valida()])
    assert redator(cfg, prov, banco).escrever(item)
    assert len(prov.chamadas) == 2


def test_erro_definitivo_da_ia_vira_erro_ia(cfg, item, banco):
    with pytest.raises(ErroIA, match="ValueError"):
        redator(cfg, ProvedorFalso([ValueError("chave inválida")]), banco).escrever(item)


# ---- provedor demo ---------------------------------------------------------
def test_demo_gera_artigo_valido_e_original(cfg, item, banco):
    art = redator(cfg, ProvedorDemo(), banco).escrever(item)
    assert art.provedor == "demo"
    assert 3 <= len(art.corpo_md.split("\n\n")) <= 6
    assert not copia_excessiva(art.corpo_md, item.resumo, 25)[0]
    assert "#" in art.legenda
    assert item.fonte in art.corpo_md


def test_demo_exige_bloco_de_dados():
    with pytest.raises(ErroIA):
        ProvedorDemo().gerar("sistema", "sem dados")


# ---- provedores reais com clientes falsos (sem rede) ------------------------
RESPOSTA = json.dumps(saida_valida(), ensure_ascii=False)


class _Registro:
    def __init__(self, resposta):
        self.resposta = resposta
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.resposta


def test_openai_usa_responses_api():
    resp = SimpleNamespace(output_text=RESPOSTA, usage=SimpleNamespace(input_tokens=120, output_tokens=80))
    cliente = SimpleNamespace(responses=_Registro(resp))
    r = ProvedorOpenAI("gpt-6.2-sol", cliente=cliente, max_tokens=900).gerar("sis", "usr")
    assert r.texto == RESPOSTA and (r.tokens_entrada, r.tokens_saida) == (120, 80)
    k = cliente.responses.kwargs
    assert k["model"] == "gpt-6.2-sol" and k["instructions"] == "sis" and k["input"] == "usr"
    assert k["max_output_tokens"] == 900


def test_muse_usa_chat_completions():
    resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=RESPOSTA))],
        usage=SimpleNamespace(prompt_tokens=50, completion_tokens=40),
    )
    cliente = SimpleNamespace(chat=SimpleNamespace(completions=_Registro(resp)))
    r = ProvedorMuse("muse-spark-1.3", cliente=cliente, temperatura=0.3).gerar("sis", "usr")
    assert (r.tokens_entrada, r.tokens_saida) == (50, 40)
    k = cliente.chat.completions.kwargs
    assert k["model"] == "muse-spark-1.3" and k["temperature"] == 0.3 and "max_completion_tokens" in k
    assert k["messages"][0] == {"role": "system", "content": "sis"}


def test_anthropic_usa_messages():
    resp = SimpleNamespace(content=[SimpleNamespace(type="text", text=RESPOSTA)],
                           usage=SimpleNamespace(input_tokens=10, output_tokens=20))
    cliente = SimpleNamespace(messages=_Registro(resp))
    r = ProvedorAnthropic("claude-sonnet-5-5", cliente=cliente).gerar("sis", "usr")
    assert r.texto == RESPOSTA
    k = cliente.messages.kwargs
    assert k["system"] == "sis" and k["messages"] == [{"role": "user", "content": "usr"}]


def test_gemini_usa_interactions():
    resp = SimpleNamespace(output_text=RESPOSTA, usage=SimpleNamespace(total_input_tokens=7, total_output_tokens=9))
    cliente = SimpleNamespace(interactions=_Registro(resp))
    r = ProvedorGemini("gemini-3.8-flash", cliente=cliente).gerar("sis", "usr")
    assert (r.tokens_entrada, r.tokens_saida) == (7, 9)
    assert cliente.interactions.kwargs["system_instruction"] == "sis"


def test_gemini_alternativa_generate_content_e_estimativa_de_tokens():
    resp = SimpleNamespace(text=RESPOSTA)
    cliente = SimpleNamespace(models=SimpleNamespace(generate_content=_Registro(resp).create))
    r = ProvedorGemini("gemini-3.8-flash", cliente=cliente).gerar("sis", "usr")
    assert r.texto == RESPOSTA and r.tokens_saida > 0


@pytest.mark.parametrize("classe", [ProvedorOpenAI, ProvedorMuse, ProvedorAnthropic, ProvedorGemini])
def test_provedor_sem_chave_da_erro_claro(classe):
    with pytest.raises(ErroIA, match="defina"):
        classe("modelo")


def test_resposta_vazia_e_erro():
    cliente = SimpleNamespace(responses=_Registro(SimpleNamespace(output_text="", usage=None)))
    with pytest.raises(ErroIA, match="vazia"):
        ProvedorOpenAI("m", cliente=cliente).gerar("s", "u")


def test_criar_provedor_simulacao_sempre_demo(fazer_cfg):
    cfg = fazer_cfg(ia={"provedor": "openai"})
    assert isinstance(criar_provedor(cfg, simular=True), ProvedorDemo)
    with pytest.raises(ErroIA, match="OPENAI_API_KEY"):
        criar_provedor(cfg)
