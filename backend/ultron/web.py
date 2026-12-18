"""Application FastAPI : gabarits, filtres et routes communes (demandes, actions)."""
from __future__ import annotations

import json
import asyncio
import logging
import re
import time

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import actions, config, db, demandes, rendu

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
VERSION = str(int(time.time()))

app = FastAPI(title="Ultron", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=config.FRONTEND / "static"), name="static")
UA_MOBILE = re.compile(r"Android|iPhone|iPod|Mobile|webOS", re.I)


def est_mobile(request: Request) -> bool:
    """Téléphone = version mobile (maquettes Mobile*). ?vue=web ou ?vue=mobile force l'une ou l'autre (retenu en cookie)."""
    vue = request.query_params.get("vue") or request.cookies.get("ultron-vue")
    if vue in ("mobile", "web"):
        return vue == "mobile"
    return bool(UA_MOBILE.search(request.headers.get("user-agent", "")))


templates = Jinja2Templates(directory=str(config.FRONTEND / "templates"),
                            context_processors=[lambda request: {"mobile": est_mobile(request)}])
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
    if est_mobile(request) and (config.FRONTEND / "templates" / "m" / nom).exists():
        nom = "m/" + nom
    resp = templates.TemplateResponse(request, nom, ctx)
    vue = request.query_params.get("vue")
    if vue in ("mobile", "web"):
        resp.set_cookie("ultron-vue", vue, max_age=365 * 86400, samesite="lax")
    return resp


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
    # Migrations : tables abandonnées le 18/12 (offres, relances, planning perso, état des appareils)
    with db.cx() as con:
        for t in ("offres", "relances", "evenements", "appareils"):
            con.execute(f"DROP TABLE IF EXISTS {t}")
        con.execute("DELETE FROM excel_lecture WHERE id <> (SELECT max(id) FROM excel_lecture)")
        con.execute("DELETE FROM taches WHERE faite=1")          # plus de « cocher puis vider » : on supprime direct
        con.execute("DELETE FROM reglages WHERE cle LIKE 'lettre:%' OR cle LIKE 'avant_ignore:%' OR cle LIKE 'signal:%' "
                    "OR cle IN ('friday:actus', 'friday:actus:demande', 'auto:recherche_offres', 'auto:lecture_excel', 'auto:bourse_actus')")


@app.get("/sante")
def sante() -> JSONResponse:
    return JSONResponse({"ok": True, "version": VERSION, "heure": db.now_iso()})


@app.get("/manifest.webmanifest")
def manifest(request: Request) -> JSONResponse:
    """Manifeste d'app : chargé avec les cookies (crossorigin=use-credentials), sinon Cloudflare Access le bloque.
    Téléphone : icône claire (Léo y utilise le mode clair) ; ordinateur : icône sombre."""
    clair = est_mobile(request)
    icones = [{"src": f"/static/app/icon-{'clair-' if clair else ''}{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": p}
              for n in (192, 512) for p in ("any", "maskable")]
    return JSONResponse({
        "id": "/", "name": "Ultron", "short_name": "Ultron", "description": "Ultron, le tableau de bord de Léo",
        "start_url": "/", "scope": "/", "display": "standalone", "orientation": "portrait", "lang": "fr",
        "background_color": "#FFFFFF" if clair else "#07080A", "theme_color": "#07080A", "icons": icones,
    }, media_type="application/manifest+json")


SW = """// Ultron : service worker (app installable, notifications ; aucune donnée gardée hors ligne).
self.addEventListener('push', e => {
  let d = {}; try { d = e.data.json(); } catch (x) { d = {titre: 'Ultron', texte: e.data ? e.data.text() : ''}; }
  e.waitUntil(self.registration.showNotification(d.titre || 'Ultron', {body: d.texte || '', tag: d.tag || undefined,
    icon: '/static/app/icon-clair-192.png', badge: '/static/app/badge.png', data: {url: d.url || '/'}}));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(clients.matchAll({type: 'window', includeUncontrolled: true}).then(l => {
    for (const c of l) { if ('focus' in c) { c.navigate(url); return c.focus(); } }
    return clients.openWindow(url);
  }));
});
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><body style="background:#07080A;color:#ECEEF1;font:16px sans-serif;padding:40px 24px">Ultron est injoignable (pas de réseau ?). Réessaie dans un instant.</body>',
    {headers: {'Content-Type': 'text/html; charset=utf-8'}})));
});
"""


@app.get("/sw.js")
def service_worker() -> Response:
    return Response(SW, media_type="text/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


# --- Notifications (Web Push) ---------------------------------------------------

@app.get("/notifs/cle")
def notifs_cle() -> JSONResponse:
    from . import notifs
    return JSONResponse({"cle": notifs.cle_publique()})


@app.post("/notifs/abonner")
async def notifs_abonner(request: Request) -> JSONResponse:
    from . import notifs
    try:
        notifs.abonner(await request.json())
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"ok": False}, status_code=400)
    return JSONResponse({"ok": True})


@app.post("/notifs/test", response_class=HTMLResponse)
def notifs_test() -> HTMLResponse:
    from . import notifs
    n = notifs.envoyer("Ultron", "Les notifications marchent.", "/", "test")
    return HTMLResponse(toast("Notification envoyée" if n else "Aucun téléphone abonné : active les notifications sur ton téléphone."))


# --- Demander à Ultron / Vision / Jarvis / Friday ---------------------------

ROUTES_MSG = {"foot": "Ultron a passé la main à Vision (football).", "bourse": "Ultron a passé la main à Friday (bourse).",
              "domotique": "Ultron a passé la main à Jarvis (domotique).", "candidatures": "", "veille": ""}
ESSAIS = ["Quelles relances je dois faire ?", "Analyse le prochain match de Lille", "Pourquoi mon ETF a bougé ?",
          "Qu'est-ce que j'ai demain ?", "Météo de demain ?"]


@app.post("/demander", response_class=HTMLResponse)
async def demander(request: Request, question: str = Form(...), mode: str = Form("auto"),
                   page_: str = Form("accueil", alias="page"), cible: str = Form("flottant")) -> HTMLResponse:
    question = question.strip()[:2000]
    choix = {"accueil": "auto", "cand": "candidatures"}.get(mode, mode)
    m = demandes.router(question, choix if choix in ("auto", "candidatures", "foot", "bourse", "domotique", "veille") else "auto")
    if page_ == "candidatures":
        m = "candidatures"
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


PAGES_QUESTIONS = {"accueil", "candidatures", "foot", "football", "bourse", "domotique", "veille"}


@app.get("/demande/{did}", response_class=HTMLResponse)
def demande(request: Request, did: int, cible: str = "flottant") -> HTMLResponse:
    d = demandes.lire(did)
    if not d:
        return HTMLResponse("")
    resp = fragment(request, "partials/demande.html", **_ctx_demande(d, cible, d["page"], d["mode"]))
    # Question posée à un mode : rien à garder une fois la réponse affichée (sauf des actions à valider)
    if d["statut"] == "fini" and not d["actions"] and (d["page"] in PAGES_QUESTIONS or d["page"].startswith("vision:")):
        db.run("DELETE FROM demandes WHERE id=?", did)
        db.run("DELETE FROM reglages WHERE cle=?", f"actions:{did}")
    return resp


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
    resp.headers["HX-Trigger"] = json.dumps({"ultron-maj": "", "ultron-demarchage": ""})     # les cartes concernées se rechargent
    return resp


@app.post("/actions/{did}/{idx}/ignorer", response_class=HTMLResponse)
def ignorer_action(did: int, idx: int) -> HTMLResponse:
    return HTMLResponse('<div class="recap"><span class="sub">Ignoré : rien n\'a changé.</span></div>')


# Pages
from .pages import accueil, bourse, candidatures, domotique, football, trajets, veille  # noqa: E402

for mod in (accueil, candidatures, football, domotique, bourse, veille, trajets):
    app.include_router(mod.router)
