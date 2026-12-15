"""Mises à jour automatiques, une fois par jour (pas de clic, une seule demande à Claude par tâche et par jour).

Heures (Paris) :
- 07:30  relire l'Excel des candidatures (relances à jour sur l'accueil)
- 08:00  chercher de nouvelles offres
- 18:00  bourse, du lundi au vendredi : « pourquoi ça a bougé » + actus triées par impact
Si le serveur était éteint à l'heure prévue, la tâche se lance au démarrage suivant le même jour.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Callable

from . import config, db

log = logging.getLogger("ultron.planificateur")


def _taches() -> list[tuple[str, str, bool, Callable[[], int]]]:
    from .pages import bourse, candidatures
    out = [("recherche_offres", "08:00", False, candidatures.lancer_recherche),
           ("bourse_pourquoi", "18:00", True, bourse.lancer_pourquoi),
           ("bourse_actus", "18:05", True, bourse.lancer_actus)]
    if config.EXCEL_URI:
        out.insert(0, ("lecture_excel", "07:30", False, candidatures.lancer_lecture_excel))
    return out


def a_lancer(maintenant: datetime) -> list[tuple[str, Callable[[], int]]]:
    jour = maintenant.date().isoformat()
    out = []
    for nom, heure, semaine, fn in _taches():
        if semaine and maintenant.weekday() >= 5:
            continue
        if maintenant.strftime("%H:%M") >= heure and db.reglage(f"auto:{nom}") != jour:
            out.append((nom, fn))
    return out


async def boucle() -> None:
    await asyncio.sleep(20)                      # laisse le serveur démarrer
    while True:
        try:
            n = db.now_local()
            for nom, fn in a_lancer(n):
                db.set_reglage(f"auto:{nom}", n.date().isoformat())
                log.info("tâche du jour : %s", nom)
                fn()
                await asyncio.sleep(5)
        except Exception:  # noqa: BLE001
            log.exception("planificateur")
        await asyncio.sleep(60)
