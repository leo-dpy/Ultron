"""Réglages : Léo colle lui-même ses liens et clés (jamais affichés ensuite, jamais dans Git)."""
from __future__ import annotations

import ipaddress
import os

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .. import config, db

router = APIRouter()

CHAMPS = [  # (clé, libellé, aide)
    ("ICAL_ECOLE_URL", "Lien iCal école", "Hyperplanning → export iCal → copier le lien"),
    ("ICAL_PERSO_URL", "Lien iCal Google", "Google Agenda → Paramètres → Adresse secrète au format iCal"),
    ("SWITCHBOT_TOKEN", "Jeton SwitchBot", "App SwitchBot → Profil → Préférences → Options développeur"),
    ("SWITCHBOT_SECRET", "Clé secrète SwitchBot", "Même écran que le jeton"),
]
CLES = {c for c, _, _ in CHAMPS}
CACHES = {"ICAL_ECOLE_URL": "ical:%ecole:%", "ICAL_PERSO_URL": "ical:%google:%", "SWITCHBOT_TOKEN": "switchbot:%",
          "SWITCHBOT_SECRET": "switchbot:%"}
CGNAT = ipaddress.ip_network("100.64.0.0/10")     # Tailscale


def _web():
    from .. import web
    return web


def _local(request: Request) -> bool:
    """Seulement depuis le réseau de la maison ou Tailscale (pas via Internet / Cloudflare)."""
    try:
        ip = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip in CGNAT


def _etat() -> list[dict]:
    return [{"cle": c, "libelle": l, "aide": a, "defini": bool(config.env(c))} for c, l, a in CHAMPS]


def enregistrer(valeurs: dict[str, str]) -> list[str]:
    """Écrit les valeurs non vides dans secrets.env (600) et les applique sans redémarrer."""
    actuel = config.lire_secrets()
    faits = []
    for k, v in valeurs.items():
        v = v.strip().replace("\n", "").replace("\r", "")
        if k in CLES and v:
            actuel[k] = v
            os.environ[k] = v
            setattr(config, k, v)
            db.run("DELETE FROM cache WHERE cle LIKE ?", CACHES[k])
            faits.append(k)
    if faits:
        config.SECRETS.write_text("".join(f"{k}={v}\n" for k, v in actuel.items()), encoding="utf-8")
        os.chmod(config.SECRETS, 0o600)
    return faits


@router.get("/reglages", response_class=HTMLResponse)
def page(request: Request) -> HTMLResponse:
    return _web().page(request, "reglages.html", active="", champs=_etat(), local=_local(request))


@router.post("/reglages", response_class=HTMLResponse)
async def sauver(request: Request) -> HTMLResponse:
    if not _local(request) or request.headers.get("hx-request") != "true":
        return _web().fragment(request, "partials/reglages_form.html", champs=_etat(), local=False,
                               flash="Refusé : seulement depuis le réseau de la maison.")
    form = await request.form()
    faits = enregistrer({k: str(form.get(k, "")) for k in CLES})
    flash = f"✓ Enregistré : {', '.join(l for c, l, _ in CHAMPS if c in faits)}" if faits else "Rien à enregistrer."
    return _web().fragment(request, "partials/reglages_form.html", champs=_etat(), local=True, flash=flash)
