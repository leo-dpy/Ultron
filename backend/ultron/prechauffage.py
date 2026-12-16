"""Préchauffe le cache des API (ESPN, Yahoo, météo, agendas) en tâche de fond : les pages s'ouvrent sans attendre."""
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


def reste() -> None:
    """Bourse (toutes les périodes + actus), météo et planning : déjà en cache quand Léo ouvre une page."""
    from .collectors import agenda, bourse, meteo
    for p in ("1J", "1S", "1M", "6M", "1A"):
        bourse.cours(p)
    bourse.actus()
    meteo.meteo()
    from .collectors import veille
    veille.cert_fr()
    veille.kev()
    veille.actus()
    agenda.semaine(db.now_local().date())
    from . import menage
    menage.du_jour()
    from .collectors import tapo
    if tapo.configure():
        tapo.etats()


async def boucle() -> None:
    await asyncio.sleep(5)
    try:                                            # offres notées avant l'ajout du CV : une seule réévaluation
        from .pages import candidatures
        candidatures.reevaluer()
    except Exception:  # noqa: BLE001
        log.exception("réévaluation des offres")
    while True:
        for nom, fn in (("foot", foot), ("reste", reste)):
            try:
                await asyncio.to_thread(fn)
            except Exception:  # noqa: BLE001
                log.exception("préchauffage %s", nom)
        await asyncio.sleep(PERIODE)
