"""Veille cyber (Ultron) : failles importantes et nouveautés tech, brief automatique chaque matin."""
from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .. import claude, db, demandes
from ..collectors import veille

router = APIRouter()


def _web():
    from .. import web
    return web


def _ctx() -> dict:
    did = db.reglage("veille:brief:demande")
    d = demandes.lire(int(did)) if did else None
    v = db.reglage("veille:brief")
    return {"brief": json.loads(v) if v else None, "db": d if d and d["statut"] != "fini" else None,
            "cert": veille.cert_fr(), "kev": veille.kev(), "actus": veille.actus()}


@router.get("/veille", response_class=HTMLResponse)
def page(request: Request) -> HTMLResponse:
    return _web().page(request, "veille.html", active="veille", persona="ULTRON", mode="veille", **_ctx())


def _donnees() -> str:
    c, k, a = veille.cert_fr(), veille.kev(), veille.actus()
    return json.dumps({"actus_cyber_tech": [{"titre": x["titre"], "source": x["source"], "quand": x["quand"], "lien": x["lien"]}
                                            for x in a.valeur[:20]] if a.ok else "indisponible",
                       "cert_fr": c.valeur[:12] if c.ok else "indisponible",
                       "cisa_kev_recents": k.valeur if k.ok else "indisponible",
                       "date": db.now_iso()[:10]}, ensure_ascii=False)


PROMPT_BRIEF = """Fais le brief de veille cyber du jour pour Léo. Données d'Ultron (actus des sites cyber/tech, CERT-FR, CISA KEV) :
{donnees}
Complète avec WebSearch (48 dernières heures). Une vraie veille, pas seulement des failles : attaques et fuites marquantes,
failles majeures, nouveaux outils, IA et sécu, cloud, réglementation (NIS2, RGPD), annonces tech utiles à un étudiant cyber.
Réponds UNIQUEMENT par un bloc ```json :
{{"phrase":"l'essentiel du jour en 1 phrase (25 mots max)",
 "failles":[{{"titre":"...","cve":"CVE-... ou vide","produit":"...","gravite":"Critique|Haute|Moyenne","exploitee":true,
   "quoi_faire":"1 phrase","source":"site","lien":"https://..."}}],
 "tech":[{{"titre":"...","resume":"1 phrase","source":"site","lien":"https://..."}}]}}
Au plus 4 failles (les plus graves d'abord) et 5 actus (attaques, outils, tech, réglementation) dans "tech". Gravité : seulement celle d'une source, sinon "Moyenne" et dis « à vérifier » dans quoi_faire."""


def lancer_brief() -> int:
    async def apres(did: int, res: claude.Resultat) -> None:
        v = claude.premier_json(res.texte)
        if isinstance(v, dict) and (v.get("failles") or v.get("tech")):
            ordre = {"Critique": 0, "Haute": 1, "Moyenne": 2}
            v["failles"] = sorted([f for f in v.get("failles") or [] if isinstance(f, dict) and f.get("titre")],
                                  key=lambda f: ordre.get(f.get("gravite"), 3))[:5]
            v["tech"] = [t for t in v.get("tech") or [] if isinstance(t, dict) and t.get("titre")][:4]
            v.update(jour=db.now_iso()[:10], heure=db.now_iso()[11:16])
            db.set_reglage("veille:brief", json.dumps(v, ensure_ascii=False))
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='brief illisible, réessaie.' WHERE id=?", did)

    did = demandes.creer("veille", "veille:brief", "Brief de veille cyber",
                         demandes.entete("veille") + PROMPT_BRIEF.format(donnees=_donnees()), apres)
    db.set_reglage("veille:brief:demande", str(did))
    return did


@router.post("/veille/brief", response_class=HTMLResponse)
async def brief(request: Request) -> HTMLResponse:
    lancer_brief()
    return bloc_brief(request)


@router.get("/veille/brief", response_class=HTMLResponse)
def bloc_brief(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/veille_brief.html", **_ctx())
