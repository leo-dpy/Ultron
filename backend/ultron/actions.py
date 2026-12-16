"""Exécution des actions proposées par Claude, APRÈS validation de Léo."""
from __future__ import annotations

from datetime import datetime

from . import config, db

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
    if t == "evenement_ajouter":
        return f"Planning perso · « {a.get('titre', '')} » {_quand(a.get('debut', ''))}"
    if t == "evenement_deplacer":
        ev = db.row("SELECT titre, debut FROM evenements WHERE id=?", a.get("id"))
        avant = _quand(ev["debut"]) if ev else "?"
        return f"Planning perso · « {ev['titre'] if ev else '?'} » : {avant} → {_quand(a.get('debut', ''))}"
    if t == "note_creneau":
        return f"Note sur le créneau : « {a.get('note', '')} »"
    if t == "offre_ajouter":
        return (f"Ajouter l'offre « {a.get('titre', '')} » chez {a.get('entreprise', '?')}"
                f" ({a.get('type', '')}, {a.get('lieu', '')}) dans « Proposées pour toi »")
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
    if t == "evenement_ajouter":
        db.run("INSERT INTO evenements (titre, debut, fin, note, detail) VALUES (?,?,?,?,?)",
               a.get("titre", "")[:120], a.get("debut", "")[:16], a.get("fin", "")[:16], a.get("note", ""), "ajouté par Ultron")
        return "Planning mis à jour"
    if t == "evenement_deplacer":
        ev = db.row("SELECT * FROM evenements WHERE id=?", a.get("id"))
        if not ev:
            raise ValueError("événement introuvable (seuls les événements perso se déplacent)")
        nouveau = a.get("debut", "")[:16]
        fin = ev["fin"]
        if fin:
            duree = datetime.fromisoformat(fin) - datetime.fromisoformat(ev["debut"])
            fin = (datetime.fromisoformat(nouveau) + duree).strftime("%Y-%m-%dT%H:%M")
        db.run("UPDATE evenements SET debut=?, fin=?, detail='déplacé par Ultron' WHERE id=?", nouveau, fin, ev["id"])
        return "Planning mis à jour"
    if t == "note_creneau":
        cle = str(a.get("cle", ""))
        if cle.startswith("perso:"):
            db.run("UPDATE evenements SET note=? WHERE id=?", a.get("note", ""), int(cle.split(":")[1]))
        else:
            db.run("INSERT OR REPLACE INTO notes_cours (cle, note) VALUES (?,?)", cle, a.get("note", ""))
        return "Note enregistrée"
    if t == "offre_ajouter":
        ajouter_offre(a, a.get("source", "manuel"))
        return "Offre ajoutée"
    if t == "statut_candidature":
        ent = a.get("entreprise", "")
        db.run("UPDATE offres SET suivi=?, maj_le=datetime('now') WHERE lower(entreprise)=lower(?)", a.get("statut", ""), ent)
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", ent.lower(), "recap",
               "Validé : " + recap(a))
        from .pages.candidatures import ecrire_excel
        return "Validé" + ecrire_excel([{"op": "statut", "entreprise": ent, "statut": a.get("statut", ""),
                                         "date": a.get("date"), "detail": a.get("detail", "")}], ent)
    if t == "relance_faite":
        db.run("UPDATE relances SET faite=? WHERE lower(entreprise)=lower(?) AND faite='' "
               "AND id=(SELECT min(id) FROM relances WHERE lower(entreprise)=lower(?) AND faite='')",
               a.get("date", db.now_iso()[:10]), a.get("entreprise", ""), a.get("entreprise", ""))
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", a.get("entreprise", "").lower(), "recap",
               "Validé : " + recap(a))
        from .pages.candidatures import ecrire_excel
        return "Relance notée" + ecrire_excel([{"op": "relance", "entreprise": a.get("entreprise", ""),
                                                "date": a.get("date") or db.now_iso()[:10]}], a.get("entreprise", ""))
    raise ValueError("action inconnue")


def ajouter_offre(o: dict, source: str = "manuel") -> int:
    url = (o.get("url") or "").strip()
    if url:
        deja = db.row("SELECT id FROM offres WHERE url=?", url)
        if deja:
            db.run("UPDATE offres SET statut='proposee', maj_le=datetime('now') WHERE id=? AND statut IN ('expiree')", deja["id"])
            return deja["id"]
    corr = o.get("correspondance")
    try:
        corr = int(corr) if corr not in (None, "") else None
    except (TypeError, ValueError):
        corr = None
    return db.run(
        "INSERT INTO offres (url, titre, entreprise, type, lieu, correspondance, colle, bloque, resume, source) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        url, str(o.get("titre", ""))[:160], str(o.get("entreprise", ""))[:80], str(o.get("type", ""))[:30],
        str(o.get("lieu", ""))[:80], corr, str(o.get("colle", ""))[:400], str(o.get("bloque", ""))[:400],
        str(o.get("resume", ""))[:1200], source)
