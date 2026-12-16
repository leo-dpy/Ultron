"""Mises à jour automatiques, une fois par jour (pas de clic, une seule demande à Claude par tâche et par jour).

Heures (Paris), du lundi au vendredi seulement :
- 07:30  relire l'Excel des candidatures (relances à jour sur l'accueil)
- 08:00  chercher de nouvelles offres
- 08:15  brief de veille cyber (failles + nouveautés tech)
- 18:00  bourse, du lundi au vendredi : « pourquoi ça a bougé » + actus triées par impact
Rattrapage seulement dans les 3 h suivant l'heure prévue (pas de rafale au redémarrage).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Callable

from . import config, db

log = logging.getLogger("ultron.planificateur")


def _taches() -> list[tuple[str, str, bool, Callable[[], int]]]:
    from .pages import bourse, candidatures, veille
    out = [("recherche_offres", "08:00", True, candidatures.lancer_recherche),
           ("veille_brief", "08:15", True, veille.lancer_brief),
           ("bourse_pourquoi", "18:00", True, bourse.lancer_pourquoi),
           ("bourse_actus", "18:05", True, bourse.lancer_actus)]
    if config.EXCEL_URI:
        out.insert(0, ("lecture_excel", "07:30", True, candidatures.lancer_lecture_excel))
    return out


def a_lancer(maintenant: datetime) -> list[tuple[str, Callable[[], int], int]]:
    """Tâches à lancer : heure passée de moins de 3 h, pas encore réussie aujourd'hui.
    Une tâche en erreur (quota atteint, panne) est retentée 1 h plus tard, 3 fois au plus."""
    jour = maintenant.date().isoformat()
    hm = maintenant.strftime("%H:%M")
    out = []
    for nom, heure, semaine, fn in _taches():
        if semaine and maintenant.weekday() >= 5:
            continue
        h, m = map(int, heure.split(":"))
        limite = f"{min(h + 3, 23):02d}:{m:02d}"
        etat = db.reglage(f"auto:{nom}")                  # "AAAA-MM-JJ|id_demande|essais"
        d_jour, did, essais = (etat.split("|") + ["", "", "0"])[:3]
        if d_jour == jour:
            dem = db.row("SELECT statut, fini_le FROM demandes WHERE id=?", int(did)) if did.isdigit() else None
            if not dem or dem["statut"] != "erreur" or int(essais) >= 3:
                continue
            if dem["fini_le"] and (maintenant.replace(tzinfo=None) - datetime.fromisoformat(dem["fini_le"])).total_seconds() < 3600:
                continue
            out.append((nom, fn, int(essais)))
        elif heure <= hm < limite:
            out.append((nom, fn, 0))
    return out


async def boucle() -> None:
    await asyncio.sleep(20)                      # laisse le serveur démarrer
    while True:
        try:
            n = db.now_local()
            for nom, fn, essais in a_lancer(n):
                log.info("tâche du jour : %s (essai %s)", nom, essais + 1)
                did = fn()
                db.set_reglage(f"auto:{nom}", f"{n.date().isoformat()}|{did}|{essais + 1}")
                await asyncio.sleep(5)
        except Exception:  # noqa: BLE001
            log.exception("planificateur")
        await asyncio.sleep(60)
