"""Football (Vision) : matchs, classements, avis de Vision gardé jusqu'à la fin du match."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from .. import claude, db, demandes
from ..collectors import espn

router = APIRouter()


def _web():
    from .. import web
    return web


def _jours(auj: date) -> list[tuple[str, str]]:
    out = []
    for k in range(7):
        j = auj + timedelta(days=k)
        lib = "Auj." if k == 0 else "Demain" if k == 1 else f"{_web().JOURS_C[j.weekday()].capitalize()} {j.day}"
        out.append((j.isoformat(), lib))
    return out


def _purger_avis() -> None:
    db.run("DELETE FROM avis WHERE expire_le < ?", db.now_local().isoformat())


def _avis(mid: str) -> dict | None:
    r = db.row("SELECT * FROM avis WHERE match_id=?", mid)
    if not r:
        return None
    a = json.loads(r["contenu"])
    a["cree_le"] = r["cree_le"]
    return a


def trouver(ligue: str, mid: str, jour: str = "") -> dict | None:
    """Retrouve un match par son id (scoreboard du jour, sinon les 7 jours autour)."""
    auj = db.now_local().date()
    ms, _ = espn.matchs_periode([ligue], auj, 7)          # même cache que la page
    m = next((m for m in ms if m["id"] == mid), None)
    if m:
        return m
    for k in range(-1, 7):                                  # match d'une autre compétition (tableau « toutes »)
        d = espn.matchs_toutes(auj + timedelta(days=k))
        m = next((x for x in (d.valeur or []) if d.ok and x["id"] == mid), None)
        if m:
            return espn.resoudre(m) or dict(m, ligue=ligue, ligue_nom=espn.nom_ligue(ligue))
    if jour:
        d = espn.matchs(ligue, date.fromisoformat(jour[:10]))
        for m in d.valeur or []:
            if m["id"] == mid:
                return m
    ms, _ = espn.matchs_periode([ligue], auj - timedelta(days=3), 14)
    return next((m for m in ms if m["id"] == mid), None)


def _equipe_stats(ligue: str, eq: dict) -> dict:
    """Forme et moyennes sur les 5 derniers matchs (ESPN : buts, tirs, cadrés, possession)."""
    if ligue not in espn.LIGUES:
        ligue = "all"                                       # coupe nationale, Intercontinentale… : toutes compétitions
    cal = espn.calendrier_equipe(ligue, eq.get("id", "")) if eq.get("id") else None
    out = {"forme": [], "bm": None, "be": None, "tirs": None, "cadres": None, "poss": None, "source": cal}
    if not cal or not cal.ok:
        return out
    joues = cal.valeur["joues"]
    out["forme"] = cal.valeur["forme"]
    bm = be = 0
    tirs, cad, poss = [], [], []
    for m in joues:
        moi = m["dom"] if m["dom"]["id"] == eq["id"] else m["ext"]
        lui = m["ext"] if moi is m["dom"] else m["dom"]
        try:
            bm += int(moi.get("score") or 0)
            be += int(lui.get("score") or 0)
        except ValueError:
            pass
        r = espn.resume_match(ligue, m["id"], termine=True)
        if r.ok:
            for t in r.valeur["equipes"]:
                if t.get("id") == eq["id"]:
                    for lst, k in ((tirs, "tirs"), (cad, "cadres"), (poss, "possession")):
                        try:
                            lst.append(float(t[k]))
                        except (TypeError, ValueError, KeyError):
                            pass
    n = len(joues)
    if n:
        out.update(bm=bm, be=be)
    moy = lambda l: round(sum(l) / len(l), 1) if l else None  # noqa: E731
    out.update(tirs=moy(tirs), cadres=moy(cad), poss=moy(poss))
    return out


def _rangs(ligue: str) -> dict:
    t = espn.classement(ligue)
    return {r["id"]: r for r in t.valeur} if t.ok else {}


def _ctx_match(m: dict) -> dict:
    _purger_avis()
    rangs = _rangs(m["ligue"]) if m["ligue"] in espn.LIGUES and not m["ligue"].startswith("uefa") else {}
    dom, ext = _equipe_stats(m["ligue"], m["dom"]), _equipe_stats(m["ligue"], m["ext"])
    did = db.reglage(f"avis_demande:{m['id']}")
    dem = demandes.lire(int(did)) if did else None
    qr = [demandes.lire(r["id"]) for r in db.rows("SELECT id FROM demandes WHERE page=? ORDER BY id", f"vision:{m['id']}")]
    jours_avant = (datetime.fromisoformat(m["debut"]).date() - db.now_local().date()).days
    return {"m": m, "avis": _avis(m["id"]), "dem": dem if dem and dem["statut"] == "en_cours" else None,
            "dem_err": dem if dem and dem["statut"] == "erreur" else None,
            "rdom": rangs.get(m["dom"].get("id")), "rext": rangs.get(m["ext"].get("id")),
            "sdom": dom, "sext": ext, "qr": qr, "jours_avant": jours_avant}


@router.get("/football", response_class=HTMLResponse)
def page(request: Request, jour: str = "", comp: str = "", match: str = "", ligue: str = "", tous: int = 0) -> HTMLResponse:
    auj = db.now_local().date()
    comps = espn.competitions_page()
    if comp not in comps:
        comp = "tout"                                        # par défaut : toutes les compétitions
    j = date.fromisoformat(jour) if jour else auj
    ms, src = espn.matchs_periode(comps if comp == "tout" else [comp], j, 1 if jour else 7, autres=comp == "tout")
    liste = ms if tous else [x for x in ms if x["suivi"]]
    sel = None
    if match:
        sel = next((x for x in ms if x["id"] == match), None) or (trouver(ligue or comp, match) if (ligue or comp) != "tout" else None)
        if sel and sel["id"] not in {x["id"] for x in liste}:   # match cherché : ajouté à la liste, filtre gardé
            liste = sorted(liste + [sel], key=lambda x: x["debut"])
    if not sel and liste:
        sel = next((x for x in liste if x["etat"] != "post"), liste[0])
    avis_ids = {r["match_id"] for r in db.rows("SELECT match_id FROM avis")}
    tableau = None
    if comp != "tout" and espn.phase_de_ligue(comp):
        tableau = espn.classement(comp) if comp.startswith("uefa") else espn.places_europeennes(comp)
    ctx = {"jours": _jours(auj), "jour": jour, "comps": [("tout", "Tout")] + [(c, espn.LIGUES.get(c, c)) for c in comps], "comp": comp,
           "liste": liste, "src": src, "tous": tous, "avis_ids": avis_ids, "tableau": tableau,
           "avis_pcts": {r["match_id"]: json.loads(r["contenu"]).get("pct") for r in db.rows("SELECT * FROM avis")}}
    if sel:
        ctx.update(_ctx_match(sel))
    return _web().page(request, "football.html", active="foot", persona=None, mode="foot", **ctx)


@router.get("/football/match/{ligue}/{mid}", response_class=HTMLResponse)
def zone_match(request: Request, ligue: str, mid: str, jour: str = "") -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    if not m:
        return HTMLResponse('<div class="sub warn">Match introuvable chez ESPN.</div>')
    return _web().fragment(request, "partials/foot_match.html", **_ctx_match(m))


# --- Avis de Vision -------------------------------------------------------------

PROMPT_AVIS = """Analyse ce match pour Léo (il ne parie pas : il veut comprendre le match). Utilise tes outils locaux pour les chiffres.
Match : {dom} (domicile) – {ext}, {comp}, coup d'envoi {debut} (heure de Paris), id ESPN {mid}.
Données déjà lues par Ultron (ESPN, {heure}) :
{donnees}
Applique la règle des absences de ton CLAUDE.md (blessés et suspendus des deux équipes, recherche web).
Réponds UNIQUEMENT par un bloc ```json :
{{"pct":{{"dom":0,"nul":0,"ext":0}},"confiance":"faible|moyenne|haute","resume":"2 phrases",
 "raisons":[{{"cote":"dom|ext|incertain","texte":"..."}}],
 "style":{{"dom":"1 phrase","ext":"1 phrase"}},"absences":{{"dom":"...","ext":"..."}},
 "analyse":"analyse complète en Markdown, sections ## Le contexte, ## Les forces en présence, ## Le scénario probable, ## Ce qui peut tout changer, ## En résumé",
 "sources":["ESPN 21:30", "..."]}}
Les pourcentages sont TON estimation (total 100), pas une cote."""


@router.post("/football/analyser/{ligue}/{mid}", response_class=HTMLResponse)
async def analyser(request: Request, ligue: str, mid: str, jour: str = Form("")) -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    if not m:
        return HTMLResponse('<div class="sub warn">Match introuvable.</div>')
    ctx = _ctx_match(m)
    donnees = {
        "classement": {"dom": ctx["rdom"], "ext": ctx["rext"]},
        "forme_5": {"dom": ctx["sdom"]["forme"], "ext": ctx["sext"]["forme"]},
        "moyennes_5_derniers": {k: {x: ctx[s][x] for x in ("bm", "be", "tirs", "cadres", "poss")} for k, s in (("dom", "sdom"), ("ext", "sext"))},
    }
    heure = db.now_iso()[11:16]
    prompt = demandes.entete("football") + PROMPT_AVIS.format(
        dom=m["dom"]["nom"], ext=m["ext"]["nom"], comp=m["ligue_nom"], debut=m["debut"][:16].replace("T", " "), mid=mid,
        heure=heure, donnees=json.dumps(donnees, ensure_ascii=False, default=str))

    async def apres(did: int, res: claude.Resultat) -> None:
        a = claude.premier_json(res.texte)
        if isinstance(a, list):
            a = a[0] if a else None
        if not isinstance(a, dict) or "pct" not in a:
            db.run("UPDATE demandes SET statut='erreur', reponse='avis illisible, réessaie.' WHERE id=?", did)
            return
        a["etapes"] = res.etapes
        a["duree_ms"] = res.duree_ms
        db.run("INSERT OR REPLACE INTO avis (match_id, ligue, contenu, cree_le, expire_le) VALUES (?,?,?,?,?)",
               mid, ligue, json.dumps(a, ensure_ascii=False), db.now_iso(), demandes.expiration_avis(m["debut"]))

    did = demandes.creer("foot", f"avis:{mid}", f"Avis · {m['dom']['court']} – {m['ext']['court']}", prompt, apres)
    db.set_reglage(f"avis_demande:{mid}", str(did))
    db.run("DELETE FROM avis WHERE match_id=?", mid)
    return _web().fragment(request, "partials/foot_avis.html", **_ctx_match(m))


@router.get("/football/avis/{ligue}/{mid}", response_class=HTMLResponse)
def avis(request: Request, ligue: str, mid: str, jour: str = "") -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    if not m:
        return HTMLResponse("")
    ctx = _ctx_match(m)
    resp = _web().fragment(request, "partials/foot_avis.html", **ctx)
    if not ctx["dem"]:
        resp.headers["HX-Trigger"] = "ultron-avis"     # met à jour les % de l'en-tête
    return resp


@router.get("/football/entete/{ligue}/{mid}", response_class=HTMLResponse)
def entete(request: Request, ligue: str, mid: str, jour: str = "") -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    return _web().fragment(request, "partials/foot_entete.html", **_ctx_match(m)) if m else HTMLResponse("")


# --- Demander à Vision (sur le match affiché) --------------------------------------

@router.post("/football/vision/{ligue}/{mid}", response_class=HTMLResponse)
async def vision(request: Request, ligue: str, mid: str, question: str = Form(...), jour: str = Form("")) -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    if m and question.strip():
        a = _avis(mid)
        p = (demandes.entete("football") + f"Match affiché : {m['dom']['nom']} – {m['ext']['nom']} ({m['ligue_nom']}, {m['debut'][:16]}).\n"
             + (f"Ton avis déjà donné : {a.get('resume', '')}\n" if a else "")
             + "Réponds court, avec la source et l'heure de chaque chiffre. Question de Léo : " + question.strip()[:1000])
        demandes.creer("foot", f"vision:{mid}", question.strip()[:200], p)
    qr = [demandes.lire(r["id"]) for r in db.rows("SELECT id FROM demandes WHERE page=? ORDER BY id", f"vision:{mid}")]
    return _web().fragment(request, "partials/foot_vision.html", qr=qr, m=m)


@router.get("/football/vision/{ligue}/{mid}", response_class=HTMLResponse)
def vision_fil(request: Request, ligue: str, mid: str, jour: str = "") -> HTMLResponse:
    m = trouver(ligue, mid, jour)
    qr = [demandes.lire(r["id"]) for r in db.rows("SELECT id FROM demandes WHERE page=? ORDER BY id", f"vision:{mid}")]
    return _web().fragment(request, "partials/foot_vision.html", qr=qr, m=m)


# --- Autre match ---------------------------------------------------------------------

@router.post("/football/autre", response_class=HTMLResponse)
def autre(request: Request, texte: str = Form(...)) -> HTMLResponse:
    res = espn.trouver_match(texte)
    if len(res) >= 1 and texte:
        m = res[0]
        resp = HTMLResponse("")
        resp.headers["HX-Redirect"] = f"/football?match={m['id']}&ligue={m['ligue']}"
        return resp
    return HTMLResponse(_web().toast(f"Match introuvable chez ESPN pour « {texte[:60]} » (10 prochains jours)."))
