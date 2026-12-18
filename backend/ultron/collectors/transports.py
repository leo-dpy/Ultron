"""Train (API SNCF, clé gratuite SNCF_KEY saisie par Léo) et métro Ilévia (données ouvertes de la MEL).

Train : prochains trajets directs Orchies <-> Lille-Flandres, avec le temps réel (retards, suppressions).
Métro : perturbations signalées sur le métro (le métro passe toutes les 1 à 2 min : pas besoin d'horaires).
Aucun appel à Claude.
"""
from __future__ import annotations

from datetime import datetime

import httpx

from .. import config, db
from . import UA, Donnee, get_json, obtenir

SNCF = "https://api.sncf.com/v1/coverage/sncf"
ILEVIA = "https://data.lillemetropole.fr/data/ogcapi/collections/ilevia:perturbations/items"
GARES = {"orchies": "Orchies", "lille": "Lille Flandres"}


def _sncf(chemin: str, **params) -> dict:
    with httpx.Client(timeout=15, headers=UA, auth=(config.env("SNCF_KEY"), "")) as c:
        r = c.get(f"{SNCF}/{chemin}", params=params)
        r.raise_for_status()
        return r.json()


def _gare(nom: str) -> str:
    def charger() -> str:
        for p in _sncf("places", q=nom, **{"type[]": "stop_area"}).get("places", []):
            if p.get("embedded_type") == "stop_area":
                return p["id"]
        raise ValueError(f"gare introuvable : {nom}")
    return obtenir(f"sncf:gare:{nom}", 30 * 86400, "SNCF", charger).valeur or ""


def _heure(s: str) -> str:
    return f"{s[9:11]}:{s[11:13]}" if s and len(s) >= 13 else ""


def trains(de: str, vers: str, n: int = 3) -> Donnee:
    """Prochains trajets directs de -> vers (temps réel)."""
    if not config.env("SNCF_KEY"):
        return Donnee(None, "SNCF", erreur="clé SNCF à ajouter sur le homelab")

    def charger() -> list[dict]:
        a, b = _gare(GARES[de]), _gare(GARES[vers])
        if not a or not b:
            raise ValueError("gare introuvable")
        d = _sncf("journeys", **{"from": a, "to": b, "datetime": db.now_local().strftime("%Y%m%dT%H%M%S"), "count": n,
                                 "max_nb_transfers": 0, "data_freshness": "realtime"})
        out = []
        for j in d.get("journeys", []):
            sec = next((s for s in j.get("sections", []) if s.get("type") == "public_transport"), {})
            base = sec.get("base_departure_date_time") or j.get("departure_date_time", "")
            reel = sec.get("departure_date_time") or j.get("departure_date_time", "")
            retard = 0
            try:
                retard = round((datetime.strptime(reel, "%Y%m%dT%H%M%S") - datetime.strptime(base, "%Y%m%dT%H%M%S")).total_seconds() / 60)
            except ValueError:
                pass
            statut = j.get("status", "")
            out.append({"depart": _heure(base), "arrivee": _heure(j.get("arrival_date_time", "")), "retard": max(0, retard),
                        "supprime": statut == "NO_SERVICE", "perturbe": bool(statut) and statut != "NO_SERVICE",
                        "train": (sec.get("display_informations") or {}).get("headsign", "")})
        return out
    return obtenir(f"sncf:{de}:{vers}", 120, "SNCF", charger)


def metro() -> Donnee:
    """Perturbations en cours sur le métro (lignes 1 et 2)."""
    def charger() -> list[dict]:
        d = get_json(ILEVIA, params={"f": "json", "limit": 200})
        out = []
        for f in d.get("features", []):
            p = f.get("properties") or {}
            texte = " ".join(str(v) for v in p.values() if isinstance(v, str))
            bas = texte.lower()
            if "métro" not in bas and "metro" not in bas and not any(str(p.get(k, "")).upper() in ("M1", "M2", "1", "2")
                                                                for k in ("ligne", "line", "code_ligne", "route_short_name")):
                continue
            titre = next((str(p[k]) for k in ("titre", "title", "libelle", "cause", "message", "description") if p.get(k)), texte[:140])
            fin = next((str(p[k]) for k in ("date_fin", "fin", "end", "end_date", "heure_fin") if p.get(k)), "")
            out.append({"titre": titre[:200], "fin": fin[:16]})
        return out[:5]
    return obtenir("ilevia:metro", 300, "Ilévia", charger)
