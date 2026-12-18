"""Météo : Open-Meteo (gratuit, sans clé). Actuel + demain."""
from __future__ import annotations

from .. import config
from . import Donnee, get_json, obtenir

CODES = {0: "Ciel clair", 1: "Peu nuageux", 2: "Nuageux", 3: "Couvert", 45: "Brouillard", 48: "Brouillard",
         51: "Bruine", 53: "Bruine", 55: "Bruine", 61: "Pluie faible", 63: "Pluie", 65: "Forte pluie",
         71: "Neige faible", 73: "Neige", 75: "Forte neige", 80: "Averses", 81: "Averses", 82: "Fortes averses",
         95: "Orage", 96: "Orage", 99: "Orage"}


def icone(code: int, jour: bool = True) -> str:
    """Famille d'icône : soleil, lune, eclaircie, nuage, brouillard, pluie, neige, orage."""
    if code in (0, 1):
        return "soleil" if jour else "lune"
    if code == 2:
        return "eclaircie" if jour else "nuage"
    if code == 3:
        return "nuage"
    if code in (45, 48):
        return "brouillard"
    if code in (71, 73, 75, 77, 85, 86):
        return "neige"
    if code >= 95:
        return "orage"
    return "pluie"


def meteo() -> Donnee:
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={config.METEO_LAT}&longitude={config.METEO_LON}"
           "&current=temperature_2m,wind_speed_10m,weather_code,is_day"
           "&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max"
           "&timezone=Europe%2FParis&forecast_days=2")

    def charger() -> dict:
        d = get_json(url)
        cur, day = d["current"], d["daily"]
        return {
            "ville": config.METEO_VILLE,
            "temp": round(cur["temperature_2m"]), "vent": round(cur["wind_speed_10m"]),
            "ciel": CODES.get(cur["weather_code"], ""),
            "icone": icone(cur["weather_code"], bool(cur.get("is_day", 1))),
            "demain": {"min": round(day["temperature_2m_min"][1]), "max": round(day["temperature_2m_max"][1]),
                       "ciel": CODES.get(day["weather_code"][1], ""),
                       "pluie": day["precipitation_probability_max"][1]},
        }
    return obtenir("meteo", 900, "Open-Meteo", charger)
