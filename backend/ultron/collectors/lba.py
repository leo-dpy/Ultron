"""Offres en alternance : API officielle La bonne alternance (api.apprentissage.beta.gouv.fr, clé OFFRES_API_KEY)."""
from __future__ import annotations

import re
import unicodedata

from .. import config
from . import Donnee, get_json, obtenir

URL = "https://api.apprentissage.beta.gouv.fr/api/job/v1/search"
ROMES = "M1801,M1802,M1810"        # administration SI, expertise et support SI (dont sécurité), exploitation SI
MOTS = ("cyber", "securite", "soc", "pentest", "reseau", "systeme", "infra", "admin", "support", "technicien",
        "informatique", "devsecops", "cloud", "it ", " it", "sysadmin", "helpdesk", "exploitation")
EXCLUS = ("commercial", "vente", "comptab", "rh ", "marketing", "graphis")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def configure() -> bool:
    return bool(config.env("OFFRES_API_KEY"))


def _offre(j: dict) -> dict:
    o, w, c = j.get("offer") or {}, j.get("workplace") or {}, j.get("contract") or {}
    desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", o.get("description") or "")).strip()
    return {
        "id": (j.get("identifier") or {}).get("id", ""),
        "url": (j.get("apply") or {}).get("url", ""),
        "titre": o.get("title", ""),
        "entreprise": w.get("brand") or w.get("name") or w.get("legal_name") or "",
        "lieu": ((w.get("location") or {}).get("address") or "")[:80],
        "type": "Alternance",
        "debut": (c.get("start") or "")[:10],
        "duree": c.get("duration"),
        "publiee": ((o.get("publication") or {}).get("creation") or "")[:10],
        "description": desc[:900],
    }


def pertinente(o: dict) -> bool:
    t = _norm(f" {o['titre']} ")
    return any(m in t for m in MOTS) and not any(m in t for m in EXCLUS)


def recherche() -> Donnee:
    """Offres autour de Lille (30 km), filtrées sur les métiers de Léo. Cache 6 h."""
    if not configure():
        return Donnee(None, "La bonne alternance", "", False, erreur="clé API non configurée")

    def charger() -> list[dict]:
        d = get_json(URL, params={"latitude": config.METEO_LAT, "longitude": config.METEO_LON, "radius": 30,
                                  "romes": ROMES},
                     headers={"Authorization": f"Bearer {config.env('OFFRES_API_KEY')}"}, timeout=25)
        out = [_offre(j) for j in d.get("jobs", [])]
        return [o for o in out if o["url"] and o["titre"] and pertinente(o)]
    return obtenir("lba:lille", 6 * 3600, "La bonne alternance", charger)
