"""Préchauffe le cache des données lentes (ESPN) en tâche de fond : la page Football s'ouvre sans attendre l'API."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from . import db

log = logging.getLogger("ultron.prechauffage")
PERIODE = 4 * 60          # toutes les 4 min (le cache du jour dure 5 min)


def foot() -> None:
    from .collectors import espn
    from .pages import football
    auj = db.now_local().date()
    comps = espn.competitions_page()
    espn.matchs_periode(comps, auj - timedelta(days=1), 15)      # accueil (14 j), page (7 j), match d'hier
    for c in comps:
        espn.classement(c) if c.startswith("uefa") else espn.places_europeennes(c)
    for m in espn.prochains_suivis(comps, 7)[:6]:               # fiches des prochains matchs de mes équipes
        for eq in (m["dom"], m["ext"]):
            if eq.get("id"):
                football._equipe_stats(m["ligue"], eq)


async def boucle() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            await asyncio.to_thread(foot)
        except Exception:  # noqa: BLE001
            log.exception("préchauffage foot")
        await asyncio.sleep(PERIODE)
