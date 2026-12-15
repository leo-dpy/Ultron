"""Mise en forme sûre des réponses de Claude (petit Markdown → HTML échappé)."""
from __future__ import annotations

import html
import re

from markupsafe import Markup

_LIEN = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_URL = re.compile(r"(?<![\"'=>])(https?://[^\s<)]+)")
_GRAS = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")


def _inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = _LIEN.sub(lambda m: f'<a href="{html.escape(m.group(2))}" target="_blank" rel="noopener">{m.group(1)}</a>', t)
    t = _URL.sub(lambda m: f'<a href="{m.group(1)}" target="_blank" rel="noopener">{m.group(1)[:60]}</a>', t)
    t = _GRAS.sub(r"<b>\1</b>", t)
    return _CODE.sub(r"<code>\1</code>", t)


def md(texte: str) -> Markup:
    out: list[str] = []
    liste: list[str] = []

    def vider() -> None:
        if liste:
            out.append('<ul class="md-ul">' + "".join(f"<li>{x}</li>" for x in liste) + "</ul>")
            liste.clear()

    para: list[str] = []

    def fin_para() -> None:
        if para:
            out.append("<p>" + "<br>".join(para) + "</p>")
            para.clear()

    for ligne in (texte or "").splitlines():
        s = ligne.strip()
        if not s:
            fin_para(); vider(); continue
        m = re.match(r"^([-*•]|\d+[.)])\s+(.*)$", s)
        if m:
            fin_para(); liste.append(_inline(m.group(2))); continue
        h = re.match(r"^#{1,4}\s+(.*)$", s)
        if h:
            fin_para(); vider(); out.append(f'<h4 class="md-h">{_inline(h.group(1))}</h4>'); continue
        vider(); para.append(_inline(s))
    fin_para(); vider()
    return Markup("".join(out))
