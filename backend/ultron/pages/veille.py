"""Veille cyber (Ultron) : un brief de Claude chaque matin, centré sur les failles vraiment importantes."""
from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .. import claude, db, demandes

router = APIRouter()


def _web():
    from .. import web
    return web


def _ctx() -> dict:
    did = db.reglage("veille:brief:demande")
    d = demandes.lire(int(did)) if did else None
    v = db.reglage("veille:brief")
    return {"brief": json.loads(v) if v else None, "db": d if d and d["statut"] != "fini" else None}


@router.get("/veille", response_class=HTMLResponse)
def page(request: Request) -> HTMLResponse:
    return _web().page(request, "veille.html", active="veille", persona="ULTRON", mode="veille", **_ctx())


PROMPT_BRIEF = """Fais le brief de veille cyber du jour pour Léo, étudiant en cybersécurité. Cherche toi-même (WebSearch, 48 dernières heures)
dans les sources sérieuses : CERT-FR / ANSSI, CISA (failles activement exploitées), éditeurs, BleepingComputer, The Hacker News, ZATAZ, IT-Connect…
Garde seulement ce qui compte vraiment, pas le bruit : les failles majeures (exploitées, critiques, produits très répandus)
et au plus 3 autres faits marquants (grosse attaque ou fuite, outil, IA et sécu, réglementation).
Réponds UNIQUEMENT par un bloc ```json :
{{"phrase":"l'essentiel du jour en 1 phrase (25 mots max)",
 "failles":[{{"titre":"...","cve":"CVE-... ou vide","produit":"...","gravite":"Critique|Haute|Moyenne","exploitee":true,
   "quoi_faire":"1 phrase","source":"site","lien":"https://..."}}],
 "tech":[{{"titre":"...","resume":"1 phrase","source":"site","lien":"https://..."}}]}}
Au plus 5 failles, les plus graves d'abord. Gravité : seulement celle d'une source, sinon "Moyenne" et dis « à vérifier » dans quoi_faire."""


def lancer_brief() -> int:
    async def apres(did: int, res: claude.Resultat) -> None:
        v = claude.premier_json(res.texte)
        if isinstance(v, dict) and (v.get("failles") or v.get("tech")):
            ordre = {"Critique": 0, "Haute": 1, "Moyenne": 2}
            v["failles"] = sorted([f for f in v.get("failles") or [] if isinstance(f, dict) and f.get("titre")],
                                  key=lambda f: ordre.get(f.get("gravite"), 3))[:5]
            v["tech"] = [t for t in v.get("tech") or [] if isinstance(t, dict) and t.get("titre")][:3]
            v.update(jour=db.now_iso()[:10], heure=db.now_iso()[11:16])
            db.set_reglage("veille:brief", json.dumps(v, ensure_ascii=False))
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='brief illisible, réessaie.' WHERE id=?", did)

    did = demandes.creer("veille", "veille:brief", "Brief de veille cyber",
                         demandes.entete("veille") + PROMPT_BRIEF.format(), apres)
    db.set_reglage("veille:brief:demande", str(did))
    return did


@router.post("/veille/brief", response_class=HTMLResponse)
async def brief(request: Request) -> HTMLResponse:
    lancer_brief()
    return bloc_brief(request)


@router.get("/veille/brief", response_class=HTMLResponse)
def bloc_brief(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/veille_brief.html", **_ctx())
