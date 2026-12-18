"""Trajets : carburant (mes stations + autour de moi) et entretien de la voiture. Sans Claude.

La position du téléphone arrive une seule fois, quand la page s'ouvre, dans le corps d'une requête POST
(jamais dans l'adresse, donc jamais dans les journaux), sert au tri puis est oubliée.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from .. import db
from ..collectors import carburant, transports

router = APIRouter()
ENTRETIEN = (("vidange", "Vidange"), ("ct", "Contrôle technique"))


def _web():
    from .. import web
    return web


def entretien() -> list[dict]:
    auj = db.now_local().date()
    out = []
    for cle, nom in ENTRETIEN:
        d = db.reglage(f"entretien:{cle}")
        try:
            jours = (date.fromisoformat(d) - auj).days if d else None
        except ValueError:
            d, jours = "", None
        out.append({"cle": cle, "nom": nom, "date": d, "dans": jours})
    return out


@router.get("/trajets", response_class=HTMLResponse)
def page(request: Request) -> HTMLResponse:
    return _web().page(request, "trajets.html", active="trajets", persona="ULTRON", mode="accueil",
                       entretien=entretien(), flux=carburant.stations())


def _stations(request: Request, pos: tuple[float, float] | None) -> HTMLResponse:
    depuis = pos or carburant.maison()
    mes = carburant.mes_stations(depuis)
    proches = carburant.autour(pos) if pos else []
    ids = {s["id"] for s in mes}
    proches = [s for s in proches if s["id"] not in ids][:5]
    carburant.temps_de_route(depuis, mes + proches)
    return _web().fragment(request, "partials/trajets_stations.html", mes=mes, proches=proches, pos=pos,
                           flux=carburant.stations(), tomtom=bool(__import__("ultron.config", fromlist=["x"]).env("TOMTOM_KEY")))


@router.get("/trajets/stations", response_class=HTMLResponse)
def stations_maison(request: Request) -> HTMLResponse:
    return _stations(request, None)


@router.post("/trajets/stations", response_class=HTMLResponse)
def stations_ici(request: Request, lat: float = Form(...), lon: float = Form(...)) -> HTMLResponse:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return _stations(request, None)
    return _stations(request, (round(lat, 4), round(lon, 4)))


@router.post("/trajets/entretien", response_class=HTMLResponse)
def entretien_enregistrer(request: Request, cle: str = Form(...), quand: str = Form("")) -> HTMLResponse:
    if cle in dict(ENTRETIEN):
        try:
            db.set_reglage(f"entretien:{cle}", date.fromisoformat(quand).isoformat() if quand else "")
        except ValueError:
            pass
    return _web().fragment(request, "partials/trajets_entretien.html", entretien=entretien())


@router.get("/trajets/transports", response_class=HTMLResponse)
def bloc_transports(request: Request) -> HTMLResponse:
    """Train Orchies <-> Lille-Flandres (dans l'ordre du moment : aller le matin, retour l'après-midi) et métro."""
    aller, retour = transports.trains("orchies", "lille"), transports.trains("lille", "orchies")
    sens = [("Orchies → Lille-Flandres", aller), ("Lille-Flandres → Orchies", retour)]
    if db.now_local().hour >= 14:
        sens.reverse()
    return _web().fragment(request, "partials/trajets_transports.html", sens=sens, metro=transports.metro())
