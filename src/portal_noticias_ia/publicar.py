"""Etapa opcional — envio do site gerado para o servidor: pasta local, rsync ou FTP(S).

Para GitHub Pages, Netlify, Vercel ou Cloudflare Pages basta apontar para a pasta ``public/``
(veja o README); este módulo cobre hospedagens tradicionais.
"""

from __future__ import annotations

import ftplib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from .config import Config
from .util import log

ENV_SENHA_FTP = "FTP_SENHA"


class ErroPublicarSite(Exception):
    pass


def copiar_para_pasta(origem: Path, destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    total = 0
    for arq in origem.rglob("*"):
        if arq.is_file():
            alvo = destino / arq.relative_to(origem)
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arq, alvo)
            total += 1
    return total


def comando_rsync(origem: Path, destino: str, opcoes: list[str]) -> list[str]:
    return ["rsync", *opcoes, f"{origem.as_posix().rstrip('/')}/", destino]


def enviar_ftp(origem: Path, ftp: ftplib.FTP, diretorio: str = "/") -> int:
    """Envia recursivamente ``origem`` para ``diretorio`` usando uma conexão FTP já autenticada."""
    total = 0

    def garantir_dir(caminho: str) -> None:
        atual = ""
        for parte in [p for p in caminho.split("/") if p]:
            atual += "/" + parte
            try:
                ftp.mkd(atual)
            except ftplib.error_perm:
                pass  # já existe

    base = "/" + diretorio.strip("/") if diretorio.strip("/") else ""
    garantir_dir(base or "/")
    for arq in sorted(origem.rglob("*")):
        rel = arq.relative_to(origem).as_posix()
        remoto = f"{base}/{rel}"
        if arq.is_dir():
            garantir_dir(remoto)
        else:
            with open(arq, "rb") as fh:
                ftp.storbinary(f"STOR {remoto}", fh)
            total += 1
    return total


def publicar_site(
    cfg: Config,
    executar: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    fabrica_ftp: Callable[[], ftplib.FTP] | None = None,
) -> str:
    pub = cfg.publicacao
    origem = cfg.dir_saida
    if not pub.destino:
        return "nenhum destino de publicação configurado ([publicacao].destino)"
    if not origem.exists():
        raise ErroPublicarSite(f"pasta do site não encontrada: {origem} (rode 'portal-ia site' antes)")

    if pub.destino == "pasta":
        if not pub.pasta:
            raise ErroPublicarSite("configure [publicacao].pasta")
        destino = cfg.caminho(pub.pasta)
        if destino.resolve() == origem.resolve():
            raise ErroPublicarSite("a pasta de destino é a própria pasta do site")
        n = copiar_para_pasta(origem, destino)
        return f"{n} arquivo(s) copiados para {destino}"

    if pub.destino == "rsync":
        if not pub.rsync_destino:
            raise ErroPublicarSite("configure [publicacao].rsync_destino (ex.: usuario@servidor:/var/www/portal)")
        if executar is subprocess.run and not shutil.which("rsync"):
            raise ErroPublicarSite("rsync não encontrado no PATH")
        cmd = comando_rsync(origem, pub.rsync_destino, pub.rsync_opcoes)
        log.info("executando: %s", " ".join(cmd))
        r = executar(cmd, check=False, capture_output=True, text=True)
        if r.returncode != 0:
            raise ErroPublicarSite(f"rsync falhou (código {r.returncode}): {(r.stderr or '').strip()[:300]}")
        return f"site sincronizado com {pub.rsync_destino}"

    if pub.destino == "ftp":
        if fabrica_ftp is None:
            senha = os.environ.get(ENV_SENHA_FTP, "")
            if not (pub.ftp_host and pub.ftp_usuario and senha):
                raise ErroPublicarSite(f"configure ftp_host, ftp_usuario e a variável {ENV_SENHA_FTP}")

            def fabrica_ftp() -> ftplib.FTP:
                ftp: ftplib.FTP = ftplib.FTP_TLS(pub.ftp_host, timeout=60) if pub.ftp_tls else ftplib.FTP(pub.ftp_host, timeout=60)
                ftp.login(pub.ftp_usuario, senha)
                if isinstance(ftp, ftplib.FTP_TLS):
                    ftp.prot_p()
                return ftp

        ftp = fabrica_ftp()
        try:
            n = enviar_ftp(origem, ftp, pub.ftp_diretorio)
        finally:
            try:
                ftp.quit()
            except Exception:  # pragma: no cover
                pass
        return f"{n} arquivo(s) enviados por FTP para {pub.ftp_host}{pub.ftp_diretorio}"

    raise ErroPublicarSite(f"destino desconhecido: {pub.destino}")  # pragma: no cover
