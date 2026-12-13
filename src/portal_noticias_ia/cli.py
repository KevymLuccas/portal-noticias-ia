"""Linha de comando ``portal-ia``."""

from __future__ import annotations

import argparse
import os
import sys
import time
from importlib import resources
from pathlib import Path
from typing import Callable, Sequence

from . import __version__
from .config import ENV_CHAVES, Config, ErroConfig, carregar_config, chave_api
from .util import agora_utc, configurar_log, dia_local, log

AJUDA = """Portal de Notícias IA — um portal de notícias que roda sozinho.

Fluxo típico:
  portal-ia iniciar                 cria config.toml e .env.example na pasta atual
  portal-ia rodar --simular         testa tudo sem gastar com IA e sem postar
  portal-ia rodar                   coleta, escreve, gera o site, publica e posta
  portal-ia agendar --a-cada 60     repete a cada 60 minutos
"""


def _forcar_utf8() -> None:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover
            pass


def _carregar(args: argparse.Namespace) -> Config:
    cfg = carregar_config(args.config)
    if getattr(args, "max", None) is not None:
        cfg.redacao.artigos_por_execucao = args.max
    return cfg


# ---- comandos -------------------------------------------------------------
def cmd_iniciar(args: argparse.Namespace) -> int:
    pasta = Path(args.pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    modelos = resources.files("portal_noticias_ia") / "modelos"
    arquivos = {"config.toml": "config.toml", ".env.example": "env.example"}
    for destino, origem in arquivos.items():
        alvo = pasta / destino
        if alvo.exists() and not args.forcar:
            print(f"- {alvo} já existe (use --forcar para sobrescrever)")
            continue
        alvo.write_text((modelos / origem).read_text(encoding="utf-8"), encoding="utf-8")
        print(f"+ {alvo}")
    print("\nPróximos passos:\n  1. edite config.toml (nome do site, URL, categorias e feeds)\n"
          "  2. portal-ia rodar --simular\n  3. copie .env.example para .env, coloque a chave da IA e mude [ia].provedor")
    return 0


def cmd_rodar(args: argparse.Namespace) -> int:
    from .pipeline import Pipeline

    cfg = _carregar(args)
    rel = Pipeline(cfg, simular=args.simular).rodar(
        publicar=not args.sem_publicar, redes=not args.sem_redes
    )
    print(rel.resumo())
    return 1 if rel.erros else 0


def cmd_agendar(args: argparse.Namespace, dormir: Callable[[float], None] = time.sleep) -> int:
    from .pipeline import Pipeline

    if args.a_cada <= 0:
        print("--a-cada precisa ser maior que zero", file=sys.stderr)
        return 2
    execucao = 0
    print(f"Agendado: uma execução a cada {args.a_cada} minuto(s). Ctrl+C para parar.")
    try:
        while True:
            execucao += 1
            try:
                cfg = _carregar(args)  # relê o config a cada ciclo: dá para editar sem reiniciar
                rel = Pipeline(cfg, simular=args.simular).rodar(
                    publicar=not args.sem_publicar, redes=not args.sem_redes
                )
                print(rel.resumo(), flush=True)
            except ErroConfig as exc:
                log.error("%s", exc)
            except Exception as exc:  # o laço não pode morrer por causa de uma execução ruim
                log.exception("execução %d falhou: %s", execucao, exc)
            if args.vezes and execucao >= args.vezes:
                return 0
            log.info("próxima execução em %d minuto(s)", args.a_cada)
            dormir(args.a_cada * 60)
    except KeyboardInterrupt:
        print("\nAgendamento encerrado.")
        return 0


def cmd_coletar(args: argparse.Namespace) -> int:
    from .pipeline import Pipeline

    cfg = _carregar(args)
    rel = Pipeline(cfg, simular=args.simular).rodar(escrever=False, gerar_site=False, publicar=False, redes=False)
    col = rel.coleta
    assert col is not None
    print(f"{'Categoria':<20} {'lidos':>6} {'novos':>6}")
    for cat in cfg.categorias:
        print(f"{cat.nome:<20} {col.lidos.get(cat.slug, 0):>6} {col.novos.get(cat.slug, 0):>6}")
    print(f"Duplicados ignorados: {col.duplicados} · antigos ignorados: {col.antigos}")
    for e in col.erros:
        print(f"! {e}")
    vazias = [c.nome for c in cfg.categorias if not col.lidos.get(c.slug)]
    if vazias:
        print(f"Atenção: nenhuma notícia lida em: {', '.join(vazias)}")
        return 1
    return 0


def cmd_site(args: argparse.Namespace) -> int:
    from .banco import Banco
    from .site import construir_site

    cfg = _carregar(args)
    if args.simular:
        cfg = cfg.modo_simulacao()
    with Banco(cfg.arquivo_banco) as banco:
        res = construir_site(cfg, banco.artigos())
    print(f"Site gerado: {res.total} página(s) em {res.saida}")
    return 0


def cmd_publicar(args: argparse.Namespace) -> int:
    from .publicar import ErroPublicarSite, publicar_site

    cfg = _carregar(args)
    try:
        print(publicar_site(cfg))
    except ErroPublicarSite as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_contas(args: argparse.Namespace) -> int:
    from .redes.automafantt import ClienteAutomaFantt, ErroAutomaFantt, nome_conta, rede_conta

    cfg = _carregar(args)
    try:
        cliente = ClienteAutomaFantt(base_url=cfg.redes.automafantt.base_url, user_agent=cfg.coleta.user_agent)
        try:
            info = cliente.verificar()
            contas = cliente.contas()
        finally:
            cliente.fechar()
    except ErroAutomaFantt as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    if info.get("canPublish") is False:
        print("Aviso: o AutomaFantt informou que esta conta ainda não pode publicar (canPublish=false).")
    if not contas:
        print("Nenhuma rede conectada. Conecte suas redes em https://automafantt.com.br e rode de novo.")
        return 0
    print(f"{'ID':<28} {'Rede':<12} Nome")
    for c in contas:
        print(f"{str(c.get('id', '?')):<28} {rede_conta(c):<12} {nome_conta(c)}")
    ids = ", ".join(f'"{c.get("id")}"' for c in contas if c.get("id"))
    print(f'\nCole no config.toml:\n[redes]\nativas = ["automafantt"]\n\n[redes.automafantt]\naccount_ids = [{ids}]')
    return 0


def cmd_verificar(args: argparse.Namespace) -> int:
    cfg = _carregar(args)
    problemas = 0
    print(f"Config: {Path(args.config).resolve()}  ✓")
    print(f"Site: {cfg.site.nome} ({cfg.site.url})")
    print(f"Categorias: {', '.join(f'{c.nome} ({len(c.feeds)} feed(s))' for c in cfg.categorias) or 'nenhuma'}")
    if not cfg.categorias or not any(c.feeds for c in cfg.categorias):
        print("  ✗ nenhuma categoria com feeds")
        problemas += 1
    prov = cfg.ia.provedor
    print(f"IA: {prov} · modelo {cfg.ia.modelo_efetivo()}")
    if prov != "demo":
        if chave_api(prov):
            print(f"  ✓ chave encontrada ({' ou '.join(ENV_CHAVES[prov])})")
        else:
            print(f"  ✗ defina {' ou '.join(ENV_CHAVES[prov])} no .env")
            problemas += 1
    else:
        print("  (modo demo: textos de exemplo, sem custo. Troque [ia].provedor para produzir de verdade.)")
    for rede in cfg.redes.ativas:
        if rede == "automafantt":
            ok = bool(os.environ.get("AUTOMAFANTT_API_KEY"))
            ids = cfg.redes.automafantt.account_ids
            print(f"Rede automafantt: chave {'✓' if ok else '✗ (AUTOMAFANTT_API_KEY)'} · {len(ids)} conta(s) no config")
            problemas += (not ok) + (not ids)
        elif rede == "meta":
            ok = bool(os.environ.get("META_ACCESS_TOKEN"))
            m = cfg.redes.meta
            print(f"Rede meta: token {'✓' if ok else '✗ (META_ACCESS_TOKEN)'} · página {m.facebook_page_id or '-'} · IG {m.instagram_user_id or '-'}")
            problemas += not ok
        elif rede == "webhook":
            ok = bool(cfg.redes.webhook.url)
            print(f"Rede webhook: url {'✓' if ok else '✗ ([redes.webhook].url)'}")
            problemas += not ok
    print(f"Publicação do site: {cfg.publicacao.destino or 'nenhuma (só gera a pasta ' + cfg.site.saida + ')'}")
    print("Tudo certo!" if not problemas else f"{problemas} problema(s) encontrado(s).")
    return 0 if not problemas else 1


def cmd_status(args: argparse.Namespace) -> int:
    from .banco import Banco

    cfg = _carregar(args)
    if args.simular:
        cfg = cfg.modo_simulacao()
    if not cfg.arquivo_banco.exists():
        print("Nenhuma execução ainda. Rode 'portal-ia rodar --simular'.")
        return 0
    dia = dia_local(agora_utc(), cfg.site.fuso)
    with Banco(cfg.arquivo_banco) as banco:
        itens = banco.contar_itens()
        tokens, custo = banco.uso_no_dia(dia)
        print(f"Itens coletados: {sum(itens.values())} ({', '.join(f'{k}: {v}' for k, v in sorted(itens.items()))})")
        print(f"Matérias hoje: {banco.artigos_no_dia(dia)}/{cfg.limites.artigos_por_dia}")
        print(f"Uso de IA hoje: {tokens} tokens · US$ {custo:.4f} (limite US$ {cfg.limites.custo_maximo_dia_usd:.2f})")
        print("Últimas matérias:")
        for a in banco.artigos(5):
            print(f"  {a.criado_em:%d/%m %H:%M}  [{a.categoria}] {a.titulo}")
    return 0


# ---- parser ---------------------------------------------------------------
def criar_parser() -> argparse.ArgumentParser:
    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument("-c", "--config", default=os.environ.get("PORTAL_IA_CONFIG", "config.toml"),
                       help="arquivo de configuração (padrão: config.toml)")
    comum.add_argument("-v", "--verbose", action="store_true", help="mostra mais detalhes no log")

    p = argparse.ArgumentParser(prog="portal-ia", description=AJUDA, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"portal-ia {__version__}")
    sub = p.add_subparsers(dest="comando", metavar="comando")

    s = sub.add_parser("iniciar", help="cria config.toml e .env.example")
    s.add_argument("--pasta", default=".")
    s.add_argument("--forcar", action="store_true")
    s.set_defaults(func=cmd_iniciar)

    def opcoes_execucao(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--simular", action="store_true",
                        help="dry-run: usa o redator demo, grava em data/simulacao e não publica nem posta")
        sp.add_argument("--max", type=int, help="máximo de matérias nesta execução")
        sp.add_argument("--sem-redes", action="store_true", help="não posta nas redes sociais")
        sp.add_argument("--sem-publicar", action="store_true", help="não envia o site para o destino")

    s = sub.add_parser("rodar", parents=[comum], help="executa o ciclo completo uma vez")
    opcoes_execucao(s)
    s.set_defaults(func=cmd_rodar)

    s = sub.add_parser("agendar", parents=[comum], help="roda o ciclo em laço")
    opcoes_execucao(s)
    s.add_argument("--a-cada", type=int, default=60, metavar="MIN", help="intervalo em minutos (padrão 60)")
    s.add_argument("--vezes", type=int, default=0, help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_agendar)

    s = sub.add_parser("coletar", parents=[comum], help="só coleta os feeds e mostra o resultado")
    s.add_argument("--simular", action="store_true")
    s.set_defaults(func=cmd_coletar)

    s = sub.add_parser("site", parents=[comum], help="só regera o site com as matérias salvas")
    s.add_argument("--simular", action="store_true")
    s.set_defaults(func=cmd_site)

    s = sub.add_parser("publicar", parents=[comum], help="envia a pasta do site para o destino configurado")
    s.set_defaults(func=cmd_publicar)

    s = sub.add_parser("contas", parents=[comum], help="lista as redes conectadas no AutomaFantt")
    s.set_defaults(func=cmd_contas)

    s = sub.add_parser("verificar", parents=[comum], help="confere config, chaves e redes")
    s.set_defaults(func=cmd_verificar)

    s = sub.add_parser("status", parents=[comum], help="resumo do banco local e do uso de IA")
    s.add_argument("--simular", action="store_true")
    s.set_defaults(func=cmd_status)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    _forcar_utf8()
    parser = criar_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    configurar_log(getattr(args, "verbose", False))
    try:
        return int(args.func(args) or 0)
    except ErroConfig as exc:
        print(f"Erro de configuração: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
