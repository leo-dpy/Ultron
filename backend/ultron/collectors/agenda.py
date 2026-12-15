"""Planning : iCal de l'école (lecture seule) + événements perso (SQLite), du lundi au vendredi."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import httpx
import icalendar
import recurring_ical_events

from .. import config, db
from . import Donnee, obtenir


def semaine_affichee(auj: date) -> date:
    """Lundi de la semaine affichée (le week-end : semaine suivante)."""
    dow = auj.weekday()
    return auj + timedelta(days=7 - dow) if dow >= 5 else auj - timedelta(days=dow)


def _ecole(debut: date, fin: date) -> Donnee:
    if not config.ICAL_ECOLE_URL:
        return Donnee(None, "iCal école", "", False, erreur="lien iCal de l'école non configuré")

    def charger() -> list[dict]:
        r = httpx.get(config.ICAL_ECOLE_URL, timeout=15, follow_redirects=True)
        r.raise_for_status()
        cal = icalendar.Calendar.from_ical(r.content)
        out = []
        for ev in recurring_ical_events.of(cal).between(debut, fin + timedelta(days=1)):
            d0 = ev.get("DTSTART").dt
            d1 = ev.get("DTEND").dt if ev.get("DTEND") else d0
            if not isinstance(d0, datetime):
                continue                              # journées entières ignorées
            d0, d1 = d0.astimezone(config.TZ), d1.astimezone(config.TZ)
            out.append({"cle": f"{ev.get('UID', '')}@{d0:%Y%m%dT%H%M}", "titre": str(ev.get("SUMMARY", "Cours")),
                        "debut": d0.strftime("%Y-%m-%dT%H:%M"), "fin": d1.strftime("%Y-%m-%dT%H:%M"),
                        "detail": str(ev.get("LOCATION", "")), "source": "ecole"})
        return out
    return obtenir(f"ical:{debut}", 3600, "iCal école", charger)


def semaine(auj: date) -> tuple[list[dict], Donnee]:
    """5 jours (lun→ven) avec les créneaux école + perso et leurs notes."""
    lundi = semaine_affichee(auj)
    vendredi = lundi + timedelta(days=4)
    ec = _ecole(lundi, vendredi)
    notes = {r["cle"]: r["note"] for r in db.rows("SELECT cle, note FROM notes_cours")}
    evs = [dict(e, note=notes.get(e["cle"], "")) for e in (ec.valeur or [])]
    for p in db.rows("SELECT * FROM evenements WHERE substr(debut,1,10) BETWEEN ? AND ?",
                     lundi.isoformat(), vendredi.isoformat()):
        evs.append({"cle": f"perso:{p['id']}", "id": p["id"], "titre": p["titre"], "debut": p["debut"],
                    "fin": p["fin"] or "", "detail": p["detail"], "note": p["note"], "source": "perso"})
    jours = []
    for k in range(5):
        j = lundi + timedelta(days=k)
        du_jour = sorted((e for e in evs if e["debut"][:10] == j.isoformat()), key=lambda e: e["debut"])
        jours.append({"date": j, "passe": j < auj, "aujourdhui": j == auj, "creneaux": du_jour})
    return jours, ec


def creneau(cle: str, auj: date) -> dict | None:
    jours, _ = semaine(auj)
    for j in jours:
        for c in j["creneaux"]:
            if c["cle"] == cle:
                return c
    return None
