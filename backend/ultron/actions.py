"""Exécution des actions proposées par Claude, APRÈS validation de Léo."""
from __future__ import annotations

from datetime import datetime

from . import db

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def _quand(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{JOURS[d.weekday()]} {d:%d/%m} à {d:%H:%M}"


def recap(a: dict) -> str:
    """Phrase courte décrivant l'action (affichée avant validation)."""
    t = a.get("action")
    if t == "tache_ajouter":
        return f"Ajouter la tâche « {a.get('libelle', '')} »" + (f" ({a['echeance']})" if a.get("echeance") else "")
    if t == "note_creneau":
        return f"Note sur le créneau : « {a.get('note', '')} »"
    if t == "statut_candidature":
        return (f"{a.get('entreprise', '')} → statut « {a.get('statut', '')} »" + (f" le {a['date']}" if a.get("date") else "")
                + (f" · {a['detail']}" if a.get("detail") else ""))
    if t == "relance_faite":
        return f"{a.get('entreprise', '')} : relance faite le {a.get('date', '')}"
    return str(a)


def executer(a: dict) -> str:
    """Applique l'action dans SQLite. Retourne le message de confirmation."""
    t = a.get("action")
    if t == "tache_ajouter":
        db.run("INSERT INTO taches (libelle, echeance) VALUES (?,?)", a.get("libelle", "").strip()[:200], a.get("echeance", "")[:30])
        return "Tâche ajoutée"
    if t == "note_creneau":
        db.run("INSERT OR REPLACE INTO notes_cours (cle, note) VALUES (?,?)", str(a.get("cle", "")), a.get("note", ""))
        return "Note enregistrée"
    if t == "statut_candidature":
        ent = a.get("entreprise", "")
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", ent.lower(), "recap",
               "Validé : " + recap(a))
        from .pages.candidatures import ecrire_excel
        return "Validé" + ecrire_excel([{"op": "statut", "entreprise": ent, "statut": a.get("statut", ""),
                                         "date": a.get("date"), "detail": a.get("detail", "")}], ent)
    if t == "relance_faite":
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", a.get("entreprise", "").lower(), "recap",
               "Validé : " + recap(a))
        from .pages.candidatures import ecrire_excel
        return "Relance notée" + ecrire_excel([{"op": "relance", "entreprise": a.get("entreprise", ""),
                                                "date": a.get("date") or db.now_iso()[:10]}], a.get("entreprise", ""))
    raise ValueError("action inconnue")

