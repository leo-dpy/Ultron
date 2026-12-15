"""Planning : école (Hyperplanning, iCal) + Google perso (iCal) + événements ajoutés dans Ultron.

Chaque calendrier se lit depuis son lien d'abonnement (relu toutes les heures : un cours déplacé
apparaît tout seul) ou, à défaut, depuis un fichier .ics importé (photo figée à l'import).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import icalendar
import recurring_ical_events

from .. import config, db
from . import Donnee, obtenir

DOSSIER = config.DATA_DIR / "agenda"
DOSSIER.mkdir(parents=True, exist_ok=True)
SOURCES = {
    "ecole": ("iCal école", lambda: config.ICAL_ECOLE_URL),
    "google": ("Google Agenda", lambda: config.env("ICAL_PERSO_URL")),
}


def semaine_affichee(auj: date) -> date:
    """Lundi de la semaine affichée (le week-end : semaine suivante)."""
    dow = auj.weekday()
    return auj + timedelta(days=7 - dow) if dow >= 5 else auj - timedelta(days=dow)


def fichier(source: str) -> Path:
    return DOSSIER / f"{source}.ics"


def origine(source: str) -> str:
    """« lien » (mis à jour tout seul), « fichier » (figé) ou « » (rien)."""
    if SOURCES[source][1]():
        return "lien"
    return "fichier" if fichier(source).exists() else ""


def _champs(desc: str) -> dict:
    """Description Hyperplanning : « Matière : …\\nIntervenant : …\\nSalle : …\\nType : …\\nMémo : … »."""
    out = {}
    for ligne in desc.splitlines():
        if " : " in ligne:
            k, v = ligne.split(" : ", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _evenement(ev, source: str) -> dict | None:
    d0 = ev.get("DTSTART").dt
    d1 = ev.get("DTEND").dt if ev.get("DTEND") else d0
    if not isinstance(d0, datetime):
        return None                                   # journées entières (fériés, vacances) ignorées
    if d0.tzinfo is None:
        d0 = d0.replace(tzinfo=config.TZ)
        d1 = d1.replace(tzinfo=config.TZ) if isinstance(d1, datetime) else d0
    d0, d1 = d0.astimezone(config.TZ), d1.astimezone(config.TZ)
    titre = str(ev.get("SUMMARY", "")).strip()
    uid = str(ev.get("UID", ""))
    if titre.lower().startswith("annulation") or uid.startswith("COURSANNULE"):
        return None
    c = _champs(str(ev.get("DESCRIPTION", "")))
    detail, salle = [], ""
    if source == "ecole":
        titre = c.get("matière") or titre.split(" - ")[0]
        salle = str(ev.get("LOCATION", "")).split(",")[0].strip() or c.get("salle", "").split(",")[0]
        for v in (salle, c.get("type", ""), c.get("intervenant", "") or c.get("intervenants", "")):
            if v:
                detail.append(v)
        memo = c.get("mémo", "")
        if titre.lower().startswith("matière à préciser") and memo:
            titre, memo = memo.capitalize(), ""
    else:
        salle = str(ev.get("LOCATION", "")).strip()
        if salle:
            detail.append(salle)
        memo = ""
    return {"cle": f"{uid}@{d0:%Y%m%dT%H%M}", "titre": titre[:80] or "(sans titre)",
            "debut": d0.strftime("%Y-%m-%dT%H:%M"), "fin": d1.strftime("%Y-%m-%dT%H:%M"),
            "detail": " · ".join(detail)[:120], "memo": memo[:80], "salle": salle[:60],
            "source": "ecole" if source == "ecole" else "perso", "externe": source}


def _lire(source: str, debut: date, fin: date) -> Donnee:
    nom, lien = SOURCES[source][0], SOURCES[source][1]()
    f = fichier(source)
    if not lien and not f.exists():
        return Donnee(None, nom, "", False, erreur="calendrier non configuré")

    def charger() -> list[dict]:
        if lien:
            r = httpx.get(lien, timeout=20, follow_redirects=True)
            r.raise_for_status()
            brut = r.content
        else:
            brut = f.read_bytes()
        cal = icalendar.Calendar.from_ical(brut)
        out = []
        for ev in recurring_ical_events.of(cal).between(debut, fin + timedelta(days=1)):
            e = _evenement(ev, source)
            if e:
                out.append(e)
        return out
    ttl = 3600 if lien else 86400
    d = obtenir(f"ical:v2:{source}:{debut}:{f.stat().st_mtime if f.exists() and not lien else 'lien'}", ttl, nom, charger)
    if d.ok and not lien:
        d.source = nom + " (fichier importé)"
    return d


def importer(source: str, contenu: bytes) -> int:
    """Enregistre un .ics importé ; renvoie le nombre d'événements. Lève ValueError si illisible."""
    if source not in SOURCES:
        raise ValueError("calendrier inconnu")
    try:
        cal = icalendar.Calendar.from_ical(contenu)
    except Exception as e:  # noqa: BLE001
        raise ValueError("fichier .ics illisible") from e
    n = sum(1 for c in cal.walk("VEVENT"))
    if not n:
        raise ValueError("aucun événement dans ce fichier")
    fichier(source).write_bytes(contenu)
    db.run("DELETE FROM cache WHERE cle LIKE ?", f"ical:%{source}:%")
    return n


def semaine(auj: date) -> tuple[list[dict], Donnee]:
    """5 jours (lun→ven) avec les créneaux école + perso et leurs notes."""
    lundi = semaine_affichee(auj)
    vendredi = lundi + timedelta(days=4)
    ec = _lire("ecole", lundi, vendredi)
    go = _lire("google", lundi, vendredi)
    notes = {r["cle"]: r["note"] for r in db.rows("SELECT cle, note FROM notes_cours")}
    evs = [dict(e, note=notes.get(e["cle"], "")) for d in (ec, go) for e in (d.valeur or [])]
    for p in db.rows("SELECT * FROM evenements WHERE substr(debut,1,10) BETWEEN ? AND ?",
                     lundi.isoformat(), vendredi.isoformat()):
        evs.append({"cle": f"perso:{p['id']}", "id": p["id"], "titre": p["titre"], "debut": p["debut"],
                    "fin": p["fin"] or "", "detail": p["detail"], "memo": "", "note": p["note"], "source": "perso",
                    "externe": ""})
    jours = []
    for k in range(5):
        j = lundi + timedelta(days=k)
        du_jour = fusionner(sorted((e for e in evs if e["debut"][:10] == j.isoformat()), key=lambda e: e["debut"]))
        jours.append({"date": j, "passe": j < auj, "aujourdhui": j == auj, "creneaux": du_jour})
    return jours, ec


def fusionner(creneaux: list[dict], pause_max: int = 90) -> list[dict]:
    """Regroupe les créneaux qui se suivent avec le même titre (OSINT 9-11, 11-13, 14-16 → 9-16)."""
    out: list[dict] = []
    for c in creneaux:
        p = out[-1] if out else None
        if (p and p["source"] == c["source"] != "perso" and p["titre"] == c["titre"] and p["fin"] and
                0 <= (datetime.fromisoformat(c["debut"]) - datetime.fromisoformat(p["fin"])).total_seconds() <= pause_max * 60):
            p["fin"] = max(p["fin"], c["fin"])
            p["cles"].append(c["cle"])
            for k in ("salle", "memo", "note"):
                if c.get(k) and c[k] not in p.get(k, "").split(" · "):
                    p[k] = f"{p[k]} · {c[k]}" if p.get(k) else c[k]
            continue
        out.append(dict(c, cles=[c["cle"]], salle=c.get("salle", "")))
    return out


def creneau(cle: str, auj: date) -> dict | None:
    jours, _ = semaine(auj)
    for j in jours:
        for c in j["creneaux"]:
            if cle in c["cles"]:
                return c
    return None


def nettoyer_nom(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()
