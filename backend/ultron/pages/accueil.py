"""Accueil : tableau de bord (planning, tâches, relances, foot, ETF, homelab, domotique)."""
from __future__ import annotations

import json

from datetime import timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from .. import db, demandes
from ..collectors import agenda, bourse, espn, meteo, proxmox, switchbot

router = APIRouter()


def _web():
    from .. import web
    return web


def _foot_ctx(comp: str | None) -> dict:
    auj = db.now_local().date()
    coupes = espn.semaine_de_coupe(auj)
    onglets = espn.COUPES if coupes else espn.CHAMPIONNATS_ACCUEIL
    if comp not in onglets:
        # onglet par défaut : la compétition où une équipe suivie joue le plus tôt
        prochains = espn.prochains_suivis(onglets, 14)
        comp = prochains[0]["ligue"] if prochains else onglets[0]
    ms, d = espn.matchs_periode([comp], auj, 7)
    a_venir = [m for m in ms if m["etat"] != "post" and m["suivi"]]
    if not a_venir:
        ms, d = espn.matchs_periode([comp], auj, 14)
        a_venir = [m for m in ms if m["etat"] != "post" and m["suivi"]]
    tableau = None
    if espn.phase_de_ligue(comp):
        tableau = espn.places_europeennes(comp) if comp not in espn.COUPES else espn.classement(comp)
    avis = {r["match_id"]: r for r in db.rows("SELECT match_id FROM avis")}
    return {"onglets": [(c, espn.COURT[c]) for c in onglets], "comp": comp, "matchs": a_venir[:3], "foot": d,
            "tableau": tableau, "avis_ids": avis}


def _a_demarcher() -> int:
    r = db.row("SELECT count(*) n FROM entreprises WHERE statut='a_contacter'")
    return r["n"] if r else 0


@router.get("/", response_class=HTMLResponse)
def accueil(request: Request) -> HTMLResponse:
    """La page s'affiche tout de suite ; les cartes qui appellent des API se chargent ensuite (HTMX)."""
    n = db.now_local()
    jours, ec = agenda.semaine(n.date())
    return _web().page(
        request, "accueil.html", active="accueil", persona=None,
        bonjour="Bonjour" if 5 <= n.hour < 18 else "Bonsoir", maintenant=n,
        relances=demandes.a_relancer(), taches=db.rows("SELECT * FROM taches ORDER BY faite, id DESC"),
        jours=jours, ecole=ec, n_demarcher=_a_demarcher())


@router.get("/accueil/entete", response_class=HTMLResponse)
def entete(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/accueil_entete.html", meteo=meteo.meteo(), pve=proxmox.etat())


@router.get("/accueil/etf", response_class=HTMLResponse)
def carte_etf(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/accueil_etf.html", etf=bourse.cours("1M"), etf_j=bourse.cours("1J"))


@router.get("/accueil/domotique", response_class=HTMLResponse)
def carte_domotique(request: Request) -> HTMLResponse:
    html = "".join(_web().templates.get_template("partials/tuile.html").render(a=a) for a in switchbot.etats().values())
    return HTMLResponse(html)


@router.get("/accueil/planning", response_class=HTMLResponse)
def planning(request: Request) -> HTMLResponse:
    jours, ec = agenda.semaine(db.now_local().date())
    return _web().fragment(request, "partials/planning.html", jours=jours, ecole=ec, n_demarcher=_a_demarcher())


@router.get("/accueil/creneau", response_class=HTMLResponse)
def creneau(request: Request, cle: str) -> HTMLResponse:
    auj = db.now_local().date()
    c = agenda.creneau(cle, auj)
    if not c:
        return planning(request)
    lundi = agenda.semaine_affichee(auj)
    jours = [lundi + timedelta(days=k) for k in range(5)]
    return _web().fragment(request, "partials/creneau.html", c=c, jours=jours)


@router.post("/accueil/creneau", response_class=HTMLResponse)
def creneau_enregistrer(request: Request, cle: str = Form(...), note: str = Form("")) -> HTMLResponse:
    note = note.strip()[:300]
    flash = "Enregistré"
    db.run("INSERT OR REPLACE INTO notes_cours (cle, note) VALUES (?,?)", cle, note)
    jours, ec = agenda.semaine(db.now_local().date())
    return _web().fragment(request, "partials/planning.html", jours=jours, ecole=ec, flash=flash,
                           n_demarcher=_a_demarcher())


# --- Tâches -------------------------------------------------------------------

def _taches(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/taches.html", taches=db.rows("SELECT * FROM taches ORDER BY faite, id DESC"))


@router.get("/taches", response_class=HTMLResponse)
def taches(request: Request) -> HTMLResponse:
    return _taches(request)


@router.post("/taches", response_class=HTMLResponse)
def tache_ajouter(request: Request, libelle: str = Form(...)) -> HTMLResponse:
    if libelle.strip():
        db.run("INSERT INTO taches (libelle) VALUES (?)", libelle.strip()[:200])
    return _taches(request)


@router.post("/taches/{tid}/supprimer", response_class=HTMLResponse)
def tache_supprimer(request: Request, tid: int) -> HTMLResponse:
    """Glisser (téléphone) ou × (ordinateur) : la tâche part, « Annuler » la remet quelques secondes."""
    t = db.row("SELECT libelle, echeance FROM taches WHERE id=?", tid)
    db.run("DELETE FROM taches WHERE id=?", tid)
    html = _web().templates.get_template("partials/taches.html").render(
        taches=db.rows("SELECT * FROM taches ORDER BY faite, id DESC"), request=request, mobile=_web().est_mobile(request))
    if t:
        db.set_reglage("taches:annuler", json.dumps(t, ensure_ascii=False))
        html += f'<div id="toast" hx-swap-oob="true">{_web().toast("Tâche supprimée", "/taches/annuler")}</div>'
    return HTMLResponse(html)


@router.post("/taches/annuler", response_class=HTMLResponse)
def tache_annuler(request: Request) -> HTMLResponse:
    t = db.reglage("taches:annuler")
    if t:
        t = json.loads(t)
        db.run("INSERT INTO taches (libelle, echeance) VALUES (?,?)", t["libelle"], t.get("echeance", ""))
        db.set_reglage("taches:annuler", "")
    resp = HTMLResponse("")
    resp.headers["HX-Trigger"] = "ultron-taches"
    return resp


# --- Cartes rechargeables -------------------------------------------------------

@router.get("/accueil/foot", response_class=HTMLResponse)
def carte_foot(request: Request, comp: str = "") -> HTMLResponse:
    return _web().fragment(request, "partials/accueil_foot.html", **_foot_ctx(comp or None))


@router.get("/accueil/relances", response_class=HTMLResponse)
def carte_relances(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/relances.html", relances=demandes.a_relancer())


@router.get("/accueil/homelab", response_class=HTMLResponse)
def carte_homelab(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/homelab.html", pve=proxmox.etat())
