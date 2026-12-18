"""Ménage, toutes les heures : Ultron ne garde que le nécessaire.

- questions posées aux modes : effacées dès que la réponse est affichée (web.py), sinon au bout de 24 h ;
- transcriptions Claude Code des modes : 24 h ;
- chats : gardés tant que la candidature est en cours ; effacés dès qu'elle est refusée (ou l'entreprise ignorée) ;
- cache des API : effacé 7 jours après expiration.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from . import db

log = logging.getLogger("ultron.menage")
HEURES = 24


def _chats_finis() -> list[str]:
    """Clés des chats sans candidature en cours : refusée dans l'Excel, ou sans entreprise ni candidature."""
    from .pages import candidatures
    lignes, _ = candidatures.excel()
    vivantes = {candidatures.cle(l.get("entreprise", "")) for l in lignes if "refus" not in str(l.get("statut", "")).lower()}
    vivantes |= {r["cle"] for r in db.rows("SELECT cle FROM entreprises WHERE statut <> 'ignoree'")}
    return [r["candidature"] for r in db.rows("SELECT DISTINCT candidature FROM messages") if r["candidature"] not in vivantes]


def purger_chats() -> int:
    """Efface les chats des candidatures refusées (et ceux sans entreprise ni candidature)."""
    n = 0
    for k in _chats_finis():
        db.run("DELETE FROM messages WHERE candidature=?", k)
        n += 1
    return n


def base() -> dict:
    limite = f"-{HEURES} hours"
    n = {
        "demandes": db.run("DELETE FROM demandes WHERE statut != 'en_cours' AND cree_le < datetime('now', ?)", limite),
        "messages": purger_chats(),
        "cache": db.run("DELETE FROM cache WHERE expire_le < ?", __import__("time").time() - 7 * 86400),
    }
    db.run("VACUUM")
    return n


def claude_code(dossier: Path | None = None) -> int:
    """Supprime les transcriptions Claude Code des modes d'Ultron (et seulement eux) de plus de 24 h."""
    dossier = dossier or Path.home() / ".claude" / "projects"
    if not dossier.is_dir():
        return 0
    limite, n = time.time() - HEURES * 3600, 0
    for projet in dossier.iterdir():
        if not (projet.is_dir() and "-ultron-modes-" in projet.name):
            continue
        for f in projet.rglob("*"):
            if f.is_file() and f.stat().st_mtime < limite:
                f.unlink()
                n += 1
    return n


def du_jour() -> None:
    """Une fois par heure (appelé par le préchauffage)."""
    heure = db.now_iso()[:13]
    if db.reglage("menage:heure") == heure:
        return
    db.set_reglage("menage:heure", heure)
    try:
        log.info("ménage : %s, transcriptions Claude Code : %s", base(), claude_code())
    except Exception:  # noqa: BLE001
        log.exception("ménage")
