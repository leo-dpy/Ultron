"""Application FastAPI : gabarits, filtres et routes communes (demandes, actions)."""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import actions, config, db, demandes, rendu

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
VERSION = str(int(time.time()))

app = FastAPI(title="Ultron", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=config.FRONTEND / "static"), name="static")
templates = Jinja2Templates(directory=str(config.FRONTEND / "templates"))
T = templates.env
T.filters["md"] = rendu.md
T.filters["recap"] = actions.recap
T.globals["version"] = VERSION
T.globals["libelles"] = demandes.LIBELLES_ACTION
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
JOURS_C = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
JOURS_L = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS_L = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
T.globals.update(MOIS=MOIS, JOURS_C=JOURS_C, JOURS_L=JOURS_L, MOIS_L=MOIS_L)


def fr_num(v: float | None, dec: int = 2) -> str:
    return "—" if v is None else f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


T.filters["fr"] = fr_num


def sparkline(points: list, w: int = 300, h: int = 70, pad: int = 4) -> str:
    """Chemin SVG d'une courbe (liste de [libellé, valeur])."""
    vals = [p[1] for p in points or [] if p and p[1] is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    pas = w / (len(vals) - 1)
    return "M" + " L".join(f"{i * pas:.1f} {pad + (h - 2 * pad) * (1 - (v - lo) / rng):.1f}" for i, v in enumerate(vals))


def go(octets: float) -> str:
    g = octets / 1024 ** 3
    return f"{g / 1024:,.1f} To".replace(".", ",") if g >= 1000 else f"{g:,.1f} Go".replace(".", ",").replace(",0 Go", " Go")


T.globals["sparkline"] = sparkline
T.filters["todate"] = lambda s: __import__("datetime").date.fromisoformat(str(s)[:10])
T.filters["go"] = go


def page(request: Request, nom: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, nom, ctx)


def fragment(request: Request, nom: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, nom, ctx)


def toast(message: str, annuler: str = "") -> Markup:
    btn = (f' <button class="btn btn-s" hx-post="{annuler}" hx-target="#toast" hx-swap="innerHTML">Annuler</button>'
           if annuler else "")
    return Markup(f'<div class="toast c8" data-auto role="status">{Markup.escape(message)}{btn}</div>')


@app.on_event("startup")
async def _demarrage() -> None:
    demandes.memoriser_boucle()
    db.init()
    if config.env("ULTRON_AUTO", "1") == "1":
        from . import planificateur, prechauffage
        demandes._TACHES.add(asyncio.get_running_loop().create_task(planificateur.boucle()))
        demandes._TACHES.add(asyncio.get_running_loop().create_task(prechauffage.boucle()))
    # Demandes coupées par un redémarrage : on les marque en erreur
    db.run("UPDATE demandes SET statut='erreur', reponse='interrompue (redémarrage du serveur)' WHERE statut='en_cours'")
    # Migrations légères (colonnes ajoutées après coup)
    with db.cx() as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(offres)")}
        if "suivi" not in cols:
            con.execute("ALTER TABLE offres ADD COLUMN suivi TEXT DEFAULT ''")


@app.get("/sante")
def sante() -> JSONResponse:
    return JSONResponse({"ok": True, "version": VERSION, "heure": db.now_iso()})


@app.get("/manifest.webmanifest")
def manifest() -> JSONResponse:
    return JSONResponse({
        "name": "Ultron", "short_name": "Ultron", "start_url": "/", "display": "standalone",
        "background_color": "#07080A", "theme_color": "#07080A",
        "icons": [{"src": "/static/icon-dark.svg", "sizes": "any", "type": "image/svg+xml"}],
    }, media_type="application/manifest+json")


# --- Demander à Ultron / Vision / Jarvis / Friday ---------------------------

ROUTES_MSG = {"foot": "Ultron a passé la main à Vision (football).", "bourse": "Ultron a passé la main à Friday (bourse).",
              "domotique": "Ultron a passé la main à Jarvis (domotique).", "candidatures": ""}
ESSAIS = ["Quelles relances je dois faire ?", "Analyse le prochain match de Lille", "Pourquoi mon ETF a bougé ?",
          "Qu'est-ce que j'ai demain ?", "Météo de demain ?"]


@app.post("/demander", response_class=HTMLResponse)
async def demander(request: Request, question: str = Form(...), mode: str = Form("auto"),
                   page_: str = Form("accueil", alias="page"), cible: str = Form("flottant")) -> HTMLResponse:
    question = question.strip()[:2000]
    from .pages import candidatures as cand
    choix = {"accueil": "auto", "cand": "candidatures"}.get(mode, mode)
    m = demandes.router(question, choix if choix in ("auto", "candidatures", "foot", "bourse", "domotique") else "auto")
    if page_ == "candidatures":
        m = "candidatures"
    if m == "candidatures" and cand.contient_lien(question):
        did = cand.lire_offre_depuis_lien(question)
    else:
        prompt = demandes.prompt_libre(m, page_, question)
        did = demandes.creer(m, page_, question, prompt)
    d = demandes.lire(did)
    ctx = _ctx_demande(d, cible, page_, m)
    return fragment(request, "partials/demande.html", **ctx)


def _ctx_demande(d: dict, cible: str, page_: str, mode: str) -> dict:
    ctx: dict = {"d": d, "cible": cible}
    if page_ == "accueil" and cible == "centre":
        ctx.update(fermer="/accueil/planning", fermer_cible="#centre", essais=ESSAIS)
        if mode != "accueil":
            ctx["route"] = ROUTES_MSG.get(mode, "")
    return ctx


@app.get("/demande/{did}", response_class=HTMLResponse)
def demande(request: Request, did: int, cible: str = "flottant") -> HTMLResponse:
    d = demandes.lire(did)
    if not d:
        return HTMLResponse("")
    return fragment(request, "partials/demande.html", **_ctx_demande(d, cible, d["page"], d["mode"]))


@app.post("/actions/{did}/{idx}", response_class=HTMLResponse)
def valider_action(request: Request, did: int, idx: int) -> HTMLResponse:
    d = demandes.lire(did)
    if not d or idx >= len(d["actions"]):
        return HTMLResponse('<div class="recap">Action introuvable.</div>')
    a = d["actions"][idx]
    try:
        msg = actions.executer(a) if idx not in d["faites"] else "Déjà fait"
    except ValueError as e:
        return HTMLResponse(f'<div class="recap"><span class="warn">Impossible : {Markup.escape(str(e))}</span></div>')
    demandes.marquer_faite(did, idx)
    d = demandes.lire(did)
    resp = fragment(request, "partials/action.html", d=d, a=a, idx=idx, fait_msg=msg + " · " + db.now_iso()[11:16])
    resp.headers["HX-Trigger"] = "ultron-maj"     # les cartes concernées se rechargent
    return resp


@app.post("/actions/{did}/{idx}/ignorer", response_class=HTMLResponse)
def ignorer_action(did: int, idx: int) -> HTMLResponse:
    return HTMLResponse('<div class="recap"><span class="sub">Ignoré : rien n\'a changé.</span></div>')


# Pages
from .pages import accueil, bourse, candidatures, domotique, football, reglages  # noqa: E402

for mod in (accueil, candidatures, football, domotique, bourse, reglages):
    app.include_router(mod.router)
