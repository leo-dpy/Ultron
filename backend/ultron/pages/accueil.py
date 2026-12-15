"""Accueil : tableau de bord (planning, tâches, relances, foot, ETF, homelab, domotique)."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, File, Form, Request, UploadFile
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
    tableau = espn.places_europeennes(comp) if comp not in espn.COUPES else espn.classement(comp)
    avis = {r["match_id"]: r for r in db.rows("SELECT match_id FROM avis")}
    return {"onglets": [(c, espn.COURT[c]) for c in onglets], "comp": comp, "matchs": a_venir[:3], "foot": d,
            "tableau": tableau, "avis_ids": avis}


def _offres_nouvelles() -> int:
    r = db.row("SELECT count(*) n FROM offres WHERE statut='proposee'")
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
        jours=jours, ecole=ec, n_offres=_offres_nouvelles(), origines={s: agenda.origine(s) for s in agenda.SOURCES})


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
    return _web().fragment(request, "partials/planning.html", jours=jours, ecole=ec, n_offres=_offres_nouvelles(),
                           origines={s: agenda.origine(s) for s in agenda.SOURCES})


@router.get("/accueil/creneau", response_class=HTMLResponse)
def creneau(request: Request, cle: str) -> HTMLResponse:
    auj = db.now_local().date()
    c = {"nouveau": True} if cle == "nouveau" else agenda.creneau(cle, auj)
    if not c:
        return planning(request)
    lundi = agenda.semaine_affichee(auj)
    jours = [lundi + timedelta(days=k) for k in range(5)]
    return _web().fragment(request, "partials/creneau.html", c=c, jours=jours)


@router.post("/accueil/creneau", response_class=HTMLResponse)
def creneau_enregistrer(request: Request, cle: str = Form(...), note: str = Form(""),
                        jour: str = Form(""), heure: str = Form("")) -> HTMLResponse:
    note = note.strip()[:300]
    flash = "Enregistré"
    if cle.startswith("perso:"):
        eid = int(cle.split(":")[1])
        ev = db.row("SELECT * FROM evenements WHERE id=?", eid)
        if ev:
            nouveau = f"{jour or ev['debut'][:10]}T{heure or ev['debut'][11:16]}"
            if nouveau != ev["debut"]:
                demandes_a = {"action": "evenement_deplacer", "id": eid, "debut": nouveau}
                from .. import actions
                actions.executer(demandes_a)
                flash = f"« {ev['titre']} » déplacé : {nouveau[8:10]}/{nouveau[5:7]} {nouveau[11:16]}"
            db.run("UPDATE evenements SET note=? WHERE id=?", note, eid)
    else:
        db.run("INSERT OR REPLACE INTO notes_cours (cle, note) VALUES (?,?)", cle, note)
    jours, ec = agenda.semaine(db.now_local().date())
    return _web().fragment(request, "partials/planning.html", jours=jours, ecole=ec, flash=flash,
                           n_offres=_offres_nouvelles(), origines={s: agenda.origine(s) for s in agenda.SOURCES})


@router.post("/accueil/evenement", response_class=HTMLResponse)
def evenement_ajouter(request: Request, titre: str = Form(...), jour: str = Form(...), heure: str = Form(...),
                      note: str = Form("")) -> HTMLResponse:
    db.run("INSERT INTO evenements (titre, debut, note) VALUES (?,?,?)", titre.strip()[:120], f"{jour}T{heure}", note.strip())
    return planning(request)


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


@router.post("/taches/{tid}/basculer", response_class=HTMLResponse)
def tache_basculer(request: Request, tid: int) -> HTMLResponse:
    db.run("UPDATE taches SET faite = 1 - faite WHERE id=?", tid)
    return _taches(request)


@router.post("/taches/menage", response_class=HTMLResponse)
def taches_menage(request: Request) -> HTMLResponse:
    db.run("DELETE FROM taches WHERE faite=1")
    return _taches(request)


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


@router.post("/accueil/agenda/import", response_class=HTMLResponse)
async def agenda_import(request: Request, source: str = Form(...), fichier: UploadFile = File(...)) -> HTMLResponse:
    contenu = await fichier.read()
    try:
        if len(contenu) > 5 * 1024 * 1024:
            raise ValueError("fichier trop lourd (5 Mo max)")
        n = agenda.importer(source, contenu)
        flash = f"{n} événements importés ({'école' if source == 'ecole' else 'Google'})"
    except ValueError as e:
        flash = f"Import refusé : {e}"
    jours, ec = agenda.semaine(db.now_local().date())
    return _web().fragment(request, "partials/planning.html", jours=jours, ecole=ec, flash=flash, n_offres=_offres_nouvelles(),
                           origines={s: agenda.origine(s) for s in agenda.SOURCES})
