"""Collecteurs d'API : les chiffres viennent d'ici, avec leur source et leur date."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from .. import db

log = logging.getLogger("ultron.collectors")
UA = {"User-Agent": "Ultron/1.0 (homelab perso)"}


@dataclass
class Donnee:
    valeur: Any = None
    source: str = ""
    recupere_le: str = ""      # ISO local
    ok: bool = False
    perime: bool = False       # valeur ancienne affichée faute de mieux
    erreur: str = ""

    @property
    def heure(self) -> str:
        return self.recupere_le[11:16] if self.recupere_le else ""


def obtenir(cle: str, ttl: float, source: str, charger: Callable[[], Any]) -> Donnee:
    """Cache SQLite : valeur fraîche, sinon appel API, sinon dernière valeur connue."""
    c = db.cache_get(cle)
    if c:
        return Donnee(c[0], source, c[1], True)
    try:
        val = charger()
        quand = db.cache_put(cle, val, ttl)
        return Donnee(val, source, quand, True)
    except Exception as e:  # noqa: BLE001 - toute panne d'API = « indisponible »
        log.warning("%s indisponible : %s", cle, e)
        vieux = db.cache_stale(cle)
        if vieux:
            return Donnee(vieux[0], source, vieux[1], True, perime=True, erreur=str(e))
        return Donnee(None, source, "", False, erreur=str(e))


def get_json(url: str, **kw: Any) -> Any:
    with httpx.Client(timeout=kw.pop("timeout", 15), headers=UA, follow_redirects=True,
                      verify=kw.pop("verify", True)) as c:
        r = c.get(url, **kw)
        r.raise_for_status()
        return r.json()
