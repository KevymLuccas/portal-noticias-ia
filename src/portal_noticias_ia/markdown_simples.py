"""Conversor Markdown → HTML mínimo e seguro.

Todo o texto é escapado antes da formatação, então HTML vindo da IA nunca chega cru ao site.
Suporta parágrafos, ``##``/``###``, listas, citações, **negrito**, *itálico*, `código` e links http(s).
"""

from __future__ import annotations

import html
import re

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_NEGRITO = re.compile(r"\*\*(.+?)\*\*")
_ITALICO = re.compile(r"(?<![\w*])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w*])")
_CODIGO = re.compile(r"`([^`]+)`")


def inline(texto: str) -> str:
    texto = html.escape(texto, quote=True)
    texto = _CODIGO.sub(r"<code>\1</code>", texto)
    texto = _LINK.sub(lambda m: f'<a href="{m.group(2)}" rel="nofollow noopener" target="_blank">{m.group(1)}</a>', texto)
    texto = _NEGRITO.sub(r"<strong>\1</strong>", texto)
    texto = _ITALICO.sub(r"<em>\1</em>", texto)
    return texto


def para_html(md: str) -> str:
    blocos = [b for b in re.split(r"\n\s*\n", (md or "").replace("\r\n", "\n").strip()) if b.strip()]
    saida: list[str] = []
    for bloco in blocos:
        linhas = [l.rstrip() for l in bloco.split("\n") if l.strip()]
        primeira = linhas[0].lstrip()
        m = re.match(r"^(#{1,6})\s+(.*)$", primeira)
        if m and len(linhas) == 1:
            nivel = min(max(len(m.group(1)), 2), 4)
            saida.append(f"<h{nivel}>{inline(m.group(2).strip())}</h{nivel}>")
        elif all(re.match(r"^\s*[-*+]\s+", l) for l in linhas):
            itens = "".join(f"<li>{inline(re.sub(r'^\s*[-*+]\s+', '', l))}</li>" for l in linhas)
            saida.append(f"<ul>{itens}</ul>")
        elif all(re.match(r"^\s*\d+[.)]\s+", l) for l in linhas):
            itens = "".join(f"<li>{inline(re.sub(r'^\s*\d+[.)]\s+', '', l))}</li>" for l in linhas)
            saida.append(f"<ol>{itens}</ol>")
        elif all(l.lstrip().startswith(">") for l in linhas):
            texto = " ".join(l.lstrip()[1:].strip() for l in linhas)
            saida.append(f"<blockquote><p>{inline(texto)}</p></blockquote>")
        elif primeira.strip() in ("---", "***", "___") and len(linhas) == 1:
            saida.append("<hr>")
        else:
            saida.append(f"<p>{inline(' '.join(l.strip() for l in linhas))}</p>")
    return "\n".join(saida)


def para_texto(md: str) -> str:
    """Remove a marcação (para descrições, RSS e índice de busca)."""
    texto = _LINK.sub(r"\1", md or "")
    texto = re.sub(r"[*_`#>]+", "", texto)
    return re.sub(r"\s+", " ", texto).strip()
