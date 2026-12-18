"""Carburant : prix officiels des stations françaises (flux instantané du ministère, gratuit, sans clé),
relevés une fois le matin ; noms et enseignes depuis OpenStreetMap (le flux officiel n'a pas les noms) ;
temps de route : OSRM (gratuit, sans clé, sans le trafic), ou TomTom avec le trafic si une clé est saisie
sur le homelab (TOMTOM_KEY).
Aucun appel à Claude.
"""
from __future__ import annotations

import io
import math
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, time, timedelta

import httpx

from .. import config, db
from . import UA, Donnee, obtenir

FLUX = "https://donnees.roulez-eco.fr/opendata/instantane"
OVERPASS = "https://overpass-api.de/api/interpreter"
CARBURANTS = ("E10", "SP95")


def _jusqua_demain_7h() -> float:
    n = db.now_local()
    cible = datetime.combine(n.date() + (timedelta(days=1) if n.time() >= time(7) else timedelta()), time(7), n.tzinfo)
    return max(600.0, (cible - n).total_seconds())


def _prix(v: str) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x / 1000, 3) if x > 100 else round(x, 3)      # ancien format en millièmes


def lire_flux(brut: bytes) -> list[dict]:
    """Zip du flux officiel -> liste compacte de stations (id, position, adresse, prix E10 / SP95)."""
    with zipfile.ZipFile(io.BytesIO(brut)) as z:
        xml = z.read(z.namelist()[0])
    out = []
    for pdv in ET.fromstring(xml).iter("pdv"):
        try:
            lat, lon = float(pdv.get("latitude")) / 100000, float(pdv.get("longitude")) / 100000
        except (TypeError, ValueError):
            continue
        prix = {}
        for p in pdv.iter("prix"):
            nom = p.get("nom")
            if nom in CARBURANTS and _prix(p.get("valeur")):
                prix[nom] = {"prix": _prix(p.get("valeur")), "maj": (p.get("maj") or "")[:16].replace(" ", "T")}
        if not prix:
            continue
        out.append({"id": pdv.get("id"), "lat": round(lat, 5), "lon": round(lon, 5), "cp": pdv.get("cp", ""),
                    "ville": (pdv.findtext("ville") or "").strip().title(), "adresse": (pdv.findtext("adresse") or "").strip(),
                    "prix": prix})
    return out


def stations() -> Donnee:
    def charger() -> list[dict]:
        with httpx.Client(timeout=60, headers=UA, follow_redirects=True) as c:
            r = c.get(FLUX)
            r.raise_for_status()
            return lire_flux(r.content)
    return obtenir("carburant:flux", _jusqua_demain_7h(), "Prix des carburants (gouv.fr)", charger)


def noms() -> dict[str, dict]:
    """Enseigne et nom de chaque station (OpenStreetMap, tag ref:FR:prix-carburants), mis à jour chaque mois."""
    def charger() -> dict:
        q = ('[out:json][timeout:180];area["ISO3166-1"="FR"][admin_level=2]->.fr;'
             'nwr["amenity"="fuel"]["ref:FR:prix-carburants"](area.fr);out tags;')
        with httpx.Client(timeout=200, headers=UA) as c:
            r = c.post(OVERPASS, data={"data": q})
            r.raise_for_status()
            out = {}
            for e in r.json().get("elements", []):
                t = e.get("tags", {})
                for ref in str(t.get("ref:FR:prix-carburants", "")).split(";"):
                    if ref.strip():
                        out[ref.strip()] = {"marque": t.get("brand", ""), "nom": t.get("name", "")}
            return out
    d = obtenir("carburant:noms", 30 * 86400, "OpenStreetMap", charger)
    return d.valeur or {} if d.ok else {}


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def favoris_conf() -> dict:
    """Dans le .env du homelab (pas dans Git : le dépôt est public et ça dirait où Léo habite).
    CARBURANT_FAVORIS="Leclerc@Orchies;Intermarché@Orchies;…" ; MAISON="lat,lon"."""
    favs = []
    for x in config.env("CARBURANT_FAVORIS").split(";"):
        if "@" in x:
            marque, ville = x.split("@", 1)
            favs.append({"marque": marque.strip(), "ville": ville.strip()})
    out = {"favoris": favs}
    try:
        lat, lon = (float(v) for v in config.env("MAISON").split(","))
        out["maison"] = {"lat": lat, "lon": lon}
    except ValueError:
        pass
    return out


def _libelle(s: dict, n: dict) -> str:
    info = n.get(s["id"], {})
    return (info.get("marque") or info.get("nom") or s["adresse"].title() or "Station").strip()


def _plus(s: dict, n: dict, pos: tuple[float, float] | None) -> dict:
    e10, sp = s["prix"].get("E10"), s["prix"].get("SP95")
    return dict(s, nom=_libelle(s, n), e10=e10["prix"] if e10 else None, sp95=sp["prix"] if sp else None,
                maj=max((x["maj"] for x in s["prix"].values()), default=""),
                km=round(distance_km(pos, (s["lat"], s["lon"])), 1) if pos else None,
                waze=f"https://waze.com/ul?ll={s['lat']},{s['lon']}&navigate=yes")


def mes_stations(pos: tuple[float, float] | None = None) -> list[dict]:
    """Les stations favorites (CARBURANT_FAVORIS : enseigne + ville), triées par prix."""
    d = stations()
    if not d.ok:
        return []
    n = noms()
    out = []
    for f in favoris_conf().get("favoris", []):
        marque, ville = str(f.get("marque", "")).lower(), str(f.get("ville", "")).lower()
        for s in d.valeur:
            if s["ville"].lower() == ville and (marque in _libelle(s, n).lower() or f.get("id") == s["id"]):
                out.append(_plus(s, n, pos))
                break
    return sorted(out, key=lambda s: (s["e10"] or s["sp95"] or 9))


def autour(pos: tuple[float, float], n_max: int = 5) -> list[dict]:
    """Les n stations les plus proches de la position, triées par prix ensuite."""
    d = stations()
    if not d.ok:
        return []
    proches = sorted(d.valeur, key=lambda s: distance_km(pos, (s["lat"], s["lon"])))[:n_max]
    n = noms()
    return sorted((_plus(s, n, pos) for s in proches), key=lambda s: (s["e10"] or s["sp95"] or 9))


def temps_de_route(pos: tuple[float, float], liste: list[dict]) -> None:
    """Ajoute « min » (temps de route en voiture) à chaque station : TomTom (trafic) si clé, sinon OSRM."""
    if not liste:
        return
    cle = config.env("TOMTOM_KEY")
    with httpx.Client(timeout=8, headers=UA) as c:
        if cle:
            for s in liste:
                try:
                    r = c.get(f"https://api.tomtom.com/routing/1/calculateRoute/{pos[0]},{pos[1]}:{s['lat']},{s['lon']}/json",
                              params={"key": cle, "traffic": "true", "routeType": "fastest"})
                    r.raise_for_status()
                    s["min"] = round(r.json()["routes"][0]["summary"]["travelTimeInSeconds"] / 60)
                except Exception:  # noqa: BLE001
                    s["min"] = None
            return
        try:                                          # OSRM : une seule requête pour toutes les stations
            pts = ";".join(f"{x[1]},{x[0]}" for x in [pos] + [(s["lat"], s["lon"]) for s in liste])
            r = c.get(f"https://router.project-osrm.org/table/v1/driving/{pts}", params={"sources": "0", "annotations": "duration"})
            r.raise_for_status()
            durees = r.json()["durations"][0][1:]
            for s, d in zip(liste, durees):
                s["min"] = max(1, round(d / 60)) if d is not None else None
        except Exception:  # noqa: BLE001 - sans temps de route, la distance reste
            pass


def maison() -> tuple[float, float]:
    m = favoris_conf().get("maison", {})
    return float(m.get("lat", config.METEO_LAT)), float(m.get("lon", config.METEO_LON))

