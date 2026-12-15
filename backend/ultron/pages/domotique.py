"""Domotique (Jarvis) : ruban LED, ampoule (état réel) ; clim, chauffage, TV (infrarouge, sans état)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from .. import db
from ..collectors import switchbot

router = APIRouter()
COULEURS = [("blanc", "Blanc", "#F4F1EA"), ("rouge", "Rouge", "#E5202F"), ("vert", "Vert", "#22C55E"),
            ("bleu", "Bleu", "#3B82F6"), ("jaune", "Jaune", "#FACC15"), ("violet", "Violet", "#A855F7")]
ICONES = {"led": "M3 12h18M6 9v6M10 9v6M14 9v6M18 9v6",
          "ampoule": "M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z",
          "clim": "M12 2v20M4.9 7l14.2 10M4.9 17L19.1 7",
          "chauffage": "M12 3c2 3 5 5 5 9a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-8z",
          "tv": "M3 6h18v11H3zM8 21h8"}


def _web():
    from .. import web
    return web


def _signal(cle: str) -> str:
    return db.reglage(f"signal:{cle}")


@router.get("/domotique", response_class=HTMLResponse)
def page(request: Request) -> HTMLResponse:
    return _web().page(request, "domotique.html", active="domotique", persona="JARVIS", mode="domotique",
                       appareils=switchbot.etats(), couleurs=COULEURS, icones=ICONES, configure=switchbot.configure(), diag=switchbot.diagnostic(), tapo_ok=__import__("ultron.collectors.tapo", fromlist=["x"]).configure(),
                       signaux={k: _signal(k) for k in ("clim", "chauffage", "tv")})


def _commande(cle: str, action: str, couleur: str = "") -> tuple[bool, str]:
    try:
        msg = switchbot.commander(cle, action, couleur)
        if switchbot.APPAREILS[cle][1] == "ir":
            db.set_reglage(f"signal:{cle}", f"{'On' if action == 'on' else 'Off'} · {db.now_iso()[11:16]}")
        return True, msg
    except (RuntimeError, ValueError) as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001 - réseau, SwitchBot en panne
        return False, f"SwitchBot ne répond pas ({e.__class__.__name__})"


def _carte(request: Request, cle: str, erreur: str = "") -> HTMLResponse:
    a = switchbot.etats()[cle]
    return _web().fragment(request, "partials/domo_carte.html", a=a, couleurs=COULEURS, icones=ICONES,
                           signal=_signal(cle), erreur=erreur)


@router.post("/domotique/{cle}/basculer", response_class=HTMLResponse)
def basculer(request: Request, cle: str, tuile: int = 0) -> HTMLResponse:
    if cle not in switchbot.APPAREILS:
        raise HTTPException(404)
    a = switchbot.etats()[cle]
    ok, msg = _commande(cle, "off" if a["allume"] else "on")
    if tuile:
        html = _web().templates.get_template("partials/tuile.html").render(a=switchbot.etats()[cle])
        if not ok:
            html += f'<div id="toast" hx-swap-oob="true">{_web().toast("Domotique : " + msg)}</div>'
        return HTMLResponse(html)
    return _carte(request, cle, "" if ok else msg)


@router.post("/domotique/{cle}/{action}", response_class=HTMLResponse)
def commande(request: Request, cle: str, action: str, couleur: str = "") -> HTMLResponse:
    if cle not in switchbot.APPAREILS or action not in ("on", "off", "couleur"):
        raise HTTPException(404)
    ok, msg = _commande(cle, action, couleur)
    return _carte(request, cle, "" if ok else msg)


# --- API locale pour l'outil de Jarvis (modes/domotique/tools/switchbot.sh) -----------------

def _local(request: Request) -> None:
    if (request.client is None or request.client.host not in ("127.0.0.1", "::1", "testclient")
            or "cf-connecting-ip" in request.headers or "x-forwarded-for" in request.headers):   # jamais via Cloudflare
        raise HTTPException(403, "réservé à Jarvis (local)")


@router.get("/api/domotique", response_class=PlainTextResponse)
def api_etat(request: Request) -> str:
    _local(request)
    lignes = [f"Source : SwitchBot · {db.now_iso()[:16].replace('T', ' ')}"]
    if not switchbot.configure():
        lignes.append("SwitchBot non configuré : indisponible")
    for a in switchbot.etats().values():
        etat = ("allumé" if a["allume"] else "éteint") + (" (état réel)" if a["reel"] else " (état inconnu : infrarouge)" if a["type"] == "ir" else " (non relu)")
        lignes.append(f"{a['cle']} | {a['nom']} | {etat}")
    return "\n".join(lignes)


@router.post("/api/domotique/{cle}/{action}", response_class=PlainTextResponse)
def api_commande(request: Request, cle: str, action: str, couleur: str = "") -> str:
    _local(request)
    if cle not in switchbot.APPAREILS or action not in ("on", "off", "couleur"):
        raise HTTPException(400, "appareil ou action inconnus")
    ok, msg = _commande(cle, action, couleur)
    if not ok:
        raise HTTPException(502, msg)
    return msg + f" · {db.now_iso()[11:16]}"
