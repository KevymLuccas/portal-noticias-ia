"""Orquestra as etapas: coleta → redação → capas → site → publicação → redes sociais."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable
from urllib.parse import urlsplit

import httpx

from .banco import Banco
from .capa import gerar_capas
from .coleta import ResultadoColeta, coletar
from .config import Config
from .extracao import LeitorPaginas
from .ia import ErroIA, ProvedorIA, criar_provedor
from .modelos_dados import Artigo, ItemFeed
from .publicar import ErroPublicarSite, publicar_site
from .redacao import ErroRedacao, LimiteAtingido, Redator
from .redes import ErroPublicacao, Postagem, Publicador, criar_publicador
from .site import construir_site
from .util import agora_utc, dia_local, log


@dataclass
class Relatorio:
    simulacao: bool = False
    coleta: ResultadoColeta | None = None
    escritos: list[str] = field(default_factory=list)
    rejeitados: list[tuple[str, str]] = field(default_factory=list)
    erros: list[str] = field(default_factory=list)
    limite: str = ""
    paginas: int = 0
    saida: str = ""
    publicacao: str = ""
    postagens: list[tuple[str, str, str, str]] = field(default_factory=list)  # rede, slug, status, detalhe

    def resumo(self) -> str:
        linhas = ["== Portal de Notícias IA" + (" (SIMULAÇÃO)" if self.simulacao else "") + " =="]
        if self.coleta:
            por_cat = ", ".join(f"{k}: {v}" for k, v in self.coleta.novos.items()) or "-"
            linhas.append(f"Coleta: {self.coleta.total_novos} novo(s) ({por_cat}); {self.coleta.duplicados} duplicado(s)")
            lidos = ", ".join(f"{k}: {v}" for k, v in self.coleta.lidos.items())
            if lidos:
                linhas.append(f"  Itens lidos por categoria: {lidos}")
            for e in self.coleta.erros:
                linhas.append(f"  ! feed com erro: {e}")
        linhas.append(f"Matérias escritas: {len(self.escritos)}")
        for titulo, motivo in self.rejeitados:
            linhas.append(f"  rejeitada: {titulo[:70]} — {motivo}")
        if self.limite:
            linhas.append(f"Limite: {self.limite}")
        if self.paginas:
            linhas.append(f"Site: {self.paginas} página(s) em {self.saida}")
        if self.publicacao:
            linhas.append(f"Publicação do site: {self.publicacao}")
        for rede, slug, status, detalhe in self.postagens:
            linhas.append(f"Rede {rede}: {slug} → {status} {detalhe}".rstrip())
        for e in self.erros:
            linhas.append(f"ERRO: {e}")
        return "\n".join(linhas)


def selecionar_balanceado(itens: list[ItemFeed], quantidade: int) -> list[ItemFeed]:
    """Escolhe itens alternando entre categorias (os mais recentes de cada uma primeiro)."""
    grupos: OrderedDict[str, list[ItemFeed]] = OrderedDict()
    for item in itens:
        grupos.setdefault(item.categoria, []).append(item)
    escolhidos: list[ItemFeed] = []
    while len(escolhidos) < quantidade and any(grupos.values()):
        for lista in grupos.values():
            if lista and len(escolhidos) < quantidade:
                escolhidos.append(lista.pop(0))
    return escolhidos


class Pipeline:
    def __init__(
        self,
        cfg: Config,
        simular: bool = False,
        http: httpx.Client | None = None,
        provedor: ProvedorIA | None = None,
        publicadores: dict[str, Publicador] | None = None,
        agora: Callable[[], datetime] = agora_utc,
        dormir: Callable[[float], None] | None = None,
    ):
        self.simular = simular
        self.cfg = cfg.modo_simulacao() if simular else cfg
        self.http = http
        self._provedor = provedor
        self.publicadores = publicadores or {}
        self.agora = agora
        self.dormir = dormir

    # ---- etapas -------------------------------------------------------
    def rodar(self, coletar_feeds: bool = True, escrever: bool = True, gerar_site: bool = True,
              publicar: bool = True, redes: bool = True) -> Relatorio:
        rel = Relatorio(simulacao=self.simular)
        http = self.http or httpx.Client(timeout=self.cfg.coleta.timeout_segundos, follow_redirects=True)
        try:
            with Banco(self.cfg.arquivo_banco) as banco:
                if coletar_feeds:
                    rel.coleta = coletar(self.cfg, banco, http, self.agora())
                if escrever:
                    self._escrever(banco, http, rel)
                if gerar_site:
                    res = construir_site(self.cfg, banco.artigos())
                    rel.paginas, rel.saida = res.total, str(res.saida)
                if publicar:
                    self._publicar_site(rel)
                if redes:
                    self._redes(banco, rel)
        finally:
            if self.http is None:
                http.close()
        return rel

    def _escrever(self, banco: Banco, http: httpx.Client, rel: Relatorio) -> None:
        agora = self.agora()
        dia = dia_local(agora, self.cfg.site.fuso)
        restantes = self.cfg.limites.artigos_por_dia - banco.artigos_no_dia(dia)
        quantidade = min(self.cfg.redacao.artigos_por_execucao, max(0, restantes))
        if restantes <= 0:
            rel.limite = f"limite diário de {self.cfg.limites.artigos_por_dia} matérias atingido"
            return
        itens = selecionar_balanceado(banco.itens_pendentes(), quantidade)
        if not itens:
            return
        try:
            provedor = self._provedor or criar_provedor(self.cfg, simular=self.simular)
        except ErroIA as exc:
            rel.erros.append(f"IA: {exc}")
            return
        if self.simular:
            log.info("simulação: usando o redator 'demo' (nenhuma API paga é chamada)")
        redator = Redator(self.cfg, provedor, banco, dia, self.agora, self.dormir)
        leitor = LeitorPaginas(http, self.cfg.coleta.user_agent, self.cfg.coleta.respeitar_robots)
        dominio = urlsplit(self.cfg.site.url).netloc
        for item in itens:
            texto = ""
            if self.cfg.redacao.buscar_texto_completo:
                texto = leitor.texto_principal(item.url, self.cfg.redacao.max_caracteres_fonte)
            try:
                artigo = redator.escrever(item, texto)
            except LimiteAtingido as exc:
                rel.limite = str(exc)
                log.warning("%s — as próximas matérias ficam para depois", exc)
                break
            except ErroRedacao as exc:
                banco.marcar_item(item.id, "rejeitado", str(exc))
                rel.rejeitados.append((item.titulo, str(exc)))
                continue
            except ErroIA as exc:
                rel.erros.append(f"IA: {exc}")
                log.error("falha na IA: %s", exc)
                break
            cat = self.cfg.categoria(artigo.categoria)
            artigo.imagens = gerar_capas(
                self.cfg.dir_midia, artigo.slug, artigo.titulo, cat.nome if cat else artigo.categoria,
                cat.cor if cat else self.cfg.site.cor_destaque, self.cfg.site.nome, dominio,
                artigo.criado_em.astimezone(), self.cfg.site.fonte_ttf,
            )
            banco.salvar_artigo(artigo, dia)
            banco.marcar_item(item.id, "processado")
            rel.escritos.append(artigo.slug)
            log.info("matéria escrita: %s", artigo.titulo)

    def _publicar_site(self, rel: Relatorio) -> None:
        if self.simular or not self.cfg.publicacao.destino:
            return
        try:
            rel.publicacao = publicar_site(self.cfg)
        except (ErroPublicarSite, OSError) as exc:
            rel.erros.append(f"publicação do site: {exc}")

    def montar_postagem(self, artigo: Artigo, agendar_para: datetime | None = None) -> Postagem:
        link = f"{self.cfg.site.url}/noticia/{artigo.slug}.html"
        partes = [artigo.legenda.strip()]
        if self.cfg.redes.incluir_link:
            partes.append(f"Leia: {link}")
        partes.append(f"{artigo.rotulo_ia}.")
        midia = self.cfg.dir_midia
        jpg = artigo.imagens.get("social_jpg")
        return Postagem(
            artigo=artigo,
            legenda="\n\n".join(partes),
            link=link,
            imagem=midia / artigo.imagens.get("social", f"{artigo.slug}/social.png"),
            imagem_jpg=midia / jpg if jpg else None,
            imagem_url_publica=f"{self.cfg.site.url}/imagens/{jpg}" if jpg else "",
            agendar_para=agendar_para,
        )

    def _redes(self, banco: Banco, rel: Relatorio) -> None:
        cfg_redes = self.cfg.redes
        if not cfg_redes.ativas:
            return
        agora = self.agora()
        recentes = [a for a in banco.artigos(200) if agora - a.criado_em <= timedelta(hours=48)]
        recentes.sort(key=lambda a: a.criado_em)
        for rede in cfg_redes.ativas:
            pendentes = [
                a for a in recentes
                if not banco.ja_postado(a.id, rede) and banco.tentativas_postagem(a.id, rede) < 3
            ][: cfg_redes.max_por_execucao]
            if not pendentes:
                continue
            if self.simular:
                for a in pendentes:
                    p = self.montar_postagem(a)
                    log.info("[simulação] postaria em %s: %s", rede, p.legenda.splitlines()[0])
                    rel.postagens.append((rede, a.slug, "simulado", ""))
                continue
            try:
                pub = self.publicadores.get(rede) or criar_publicador(rede, self.cfg)
            except ErroPublicacao as exc:
                rel.erros.append(f"{rede}: {exc}")
                continue
            try:
                for i, a in enumerate(pendentes):
                    agendar = None
                    if cfg_redes.espacamento_minutos and i > 0:
                        agendar = agora + timedelta(minutes=cfg_redes.espacamento_minutos * i)
                    try:
                        r = pub.publicar(self.montar_postagem(a, agendar))
                    except (ErroPublicacao, OSError) as exc:
                        banco.registrar_postagem(a.id, rede, "erro", str(exc), self.agora())
                        rel.postagens.append((rede, a.slug, "erro", str(exc)))
                        if getattr(exc, "status", None) == 401:
                            break
                        continue
                    if r.pulado:
                        rel.postagens.append((rede, a.slug, "pulado", r.detalhe))
                        break
                    status = "ok" if r.ok else "erro"
                    banco.registrar_postagem(a.id, rede, status, r.detalhe, self.agora())
                    rel.postagens.append((rede, a.slug, status, r.detalhe))
            finally:
                if rede not in self.publicadores:
                    pub.fechar()
