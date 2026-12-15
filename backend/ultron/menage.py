"""Ménage quotidien : l'historique d'Ultron et les transcriptions Claude Code ne gardent qu'une semaine."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from . import db

log = logging.getLogger("ultron.menage")
JOURS = 7


def base() -> dict:
    """Supprime les demandes terminées, les chats inactifs et le vieux cache de plus de 7 jours."""
    limite = f"-{JOURS} days"
    n = {
        "demandes": db.run("DELETE FROM demandes WHERE statut != 'en_cours' AND cree_le < datetime('now', ?)", limite),
        # un chat de candidature part en entier quand personne n'y a écrit depuis 7 jours
        "messages": db.run("DELETE FROM messages WHERE candidature IN (SELECT candidature FROM messages GROUP BY candidature "
                           "HAVING max(cree_le) < datetime('now', ?))", limite),
        "cache": db.run("DELETE FROM cache WHERE expire_le < datetime('now', ?)", limite),
    }
    db.run("VACUUM")
    return n


def claude_code(dossier: Path | None = None) -> int:
    """Supprime les transcriptions Claude Code des modes d'Ultron (et seulement eux) de plus de 7 jours."""
    dossier = dossier or Path.home() / ".claude" / "projects"
    if not dossier.is_dir():
        return 0
    limite, n = time.time() - JOURS * 86400, 0
    for projet in dossier.iterdir():
        if not (projet.is_dir() and "-ultron-modes-" in projet.name):
            continue
        for f in projet.rglob("*"):
            if f.is_file() and f.stat().st_mtime < limite:
                f.unlink()
                n += 1
    return n


def du_jour() -> None:
    """Une fois par jour (appelé par le préchauffage)."""
    auj = db.now_local().date().isoformat()
    if db.reglage("menage:jour") == auj:
        return
    db.set_reglage("menage:jour", auj)
    try:
        log.info("ménage : %s, transcriptions Claude Code : %s", base(), claude_code())
    except Exception:  # noqa: BLE001
        log.exception("ménage")
