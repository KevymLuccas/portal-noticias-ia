"""Testes que acessam a internet de verdade (feeds RSS públicos do config.toml).

Ficam fora da execução padrão. Rode com:  pytest -m rede
"""

import pytest
from conftest import RAIZ

from portal_noticias_ia.banco import Banco
from portal_noticias_ia.coleta import coletar
from portal_noticias_ia.config import carregar_config

pytestmark = pytest.mark.rede


def test_feeds_reais_do_config_trazem_noticias_em_todas_as_categorias(tmp_path):
    cfg = carregar_config(RAIZ / "config.toml", carregar_env=False).modo_simulacao()
    cfg.base_dir = tmp_path
    with Banco(":memory:") as banco:
        res = coletar(cfg, banco)
    vazias = [c.slug for c in cfg.categorias if not res.lidos.get(c.slug)]
    assert not vazias, f"categorias sem itens: {vazias}; erros: {res.erros}"
    assert res.total_novos > 0
