"""Bourse (Friday) : ETF Amundi PEA Monde. Explique, ne conseille jamais d'acheter ou de vendre."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from .. import claude, config, db, demandes
from ..collectors import bourse

router = APIRouter()
PERIODES = ["1J", "1S", "1M", "6M", "1A"]
# Répartition approximative du MSCI World (à vérifier sur la fiche de l'émetteur)
COMPOSITION = [("États-Unis", 70), ("Europe", 16), ("Japon", 6), ("Autres", 8)]


def _web():
    from .. import web
    return web


def _memo(cle: str) -> dict | None:
    v = db.reglage(cle)
    return json.loads(v) if v else None


def _ctx(periode: str) -> dict:
    periode = periode if periode in PERIODES else "1M"
    did_p, did_a = db.reglage("friday:pourquoi:demande"), db.reglage("friday:actus:demande")
    dp = demandes.lire(int(did_p)) if did_p else None
    da = demandes.lire(int(did_a)) if did_a else None
    pourquoi = _memo("friday:pourquoi")
    if pourquoi and pourquoi.get("jour") != db.now_iso()[:10]:
        pourquoi = None                              # « aujourd'hui » seulement
    return {"periode": periode, "periodes": PERIODES, "c": bourse.cours(periode), "j": bourse.cours("1J"),
            "pourquoi": pourquoi, "dp": dp if dp and dp["statut"] != "fini" else None,
            "actus": _memo("friday:actus"), "da": da if da and da["statut"] != "fini" else None,
            "yahoo_news": bourse.actus(), "compo": COMPOSITION,
            "etf": {"nom": config.ETF_NOM, "isin": config.ETF_ISIN, "symbole": config.ETF_SYMBOL}}


@router.get("/bourse", response_class=HTMLResponse)
def page(request: Request, periode: str = "1M") -> HTMLResponse:
    return _web().page(request, "bourse.html", active="bourse", persona="FRIDAY", mode="bourse", **_ctx(periode))


@router.get("/bourse/graphe", response_class=HTMLResponse)
def graphe(request: Request, periode: str = "1M") -> HTMLResponse:
    return _web().fragment(request, "partials/bourse_graphe.html", **_ctx(periode))


def _donnees_prompt() -> str:
    j, m, n = bourse.cours("1J"), bourse.cours("1M"), bourse.actus()
    out = {"etf": f"{config.ETF_NOM} ({config.ETF_ISIN}, {config.ETF_SYMBOL})"}
    for nom, d in (("jour", j), ("mois", m)):
        if d.ok:
            v = d.valeur
            out[nom] = {"prix": v["prix"], "variation_pct": v["variation"], "maj": v["maj"], "source": f"Yahoo Finance {d.heure}"}
        else:
            out[nom] = "indisponible"
    out["titres_yahoo"] = n.valeur if n.ok else "indisponible"
    out["composition_approx"] = dict(COMPOSITION)
    return json.dumps(out, ensure_ascii=False)


PROMPT_POURQUOI = """Explique à Léo pourquoi son ETF a bougé AUJOURD'HUI. Données d'Ultron :
{donnees}
Cherche les actus du jour (WebSearch) qui expliquent le mouvement. Explique, ne prévois rien, ne conseille rien.
Réponds UNIQUEMENT par un bloc ```json :
{{"phrase":"1 phrase de 25 mots maximum","points":["raison courte (15 mots maximum)", "..."],"sources":["nom du site"]}}
Au plus 3 points.
Si le cours du jour est indisponible, mets "phrase":"Cours du jour indisponible." et points vide."""

PROMPT_ACTUS = """Trouve les 10 actus récentes (48 h) qui touchent le plus l'ETF de Léo (MSCI World : ~70 % États-Unis,
grandes valeurs tech, euro/dollar, taux, Europe, politique, défense/SCAF). Données d'Ultron :
{donnees}
Pour chacune : impact Fort / Moyen / Faible sur l'ETF et une phrase « pour ton ETF ». Pas de conseil d'achat ou de vente.
Réponds UNIQUEMENT par un bloc ```json : liste de
{{"titre":"...","quand":"il y a 2 h","impact":"Fort|Moyen|Faible","pour_etf":"...","source":"site","lien":"https://..."}}"""


def lancer_pourquoi() -> int:
    async def apres(did: int, res: claude.Resultat) -> None:
        v = claude.premier_json(res.texte)
        if isinstance(v, dict) and v.get("phrase"):
            v["points"] = [str(p)[:160] for p in (v.get("points") or [])][:3]
            v.update(jour=db.now_iso()[:10], heure=db.now_iso()[11:16], etapes=res.etapes)
            db.set_reglage("friday:pourquoi", json.dumps(v, ensure_ascii=False))
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='réponse illisible, réessaie.' WHERE id=?", did)

    did = demandes.creer("bourse", "bourse:pourquoi", "Pourquoi ça a bougé aujourd'hui",
                         demandes.entete("bourse") + PROMPT_POURQUOI.format(donnees=_donnees_prompt()), apres)
    db.set_reglage("friday:pourquoi:demande", str(did))
    return did


@router.post("/bourse/pourquoi", response_class=HTMLResponse)
async def pourquoi(request: Request) -> HTMLResponse:
    lancer_pourquoi()
    return bloc_pourquoi(request)


@router.get("/bourse/pourquoi", response_class=HTMLResponse)
def bloc_pourquoi(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/bourse_pourquoi.html", **_ctx("1M"))


def lancer_actus() -> int:
    async def apres(did: int, res: claude.Resultat) -> None:
        v = claude.premier_json(res.texte)
        lst = v if isinstance(v, list) else [v] if isinstance(v, dict) else []
        ordre = {"Fort": 0, "Moyen": 1, "Faible": 2}
        lst = sorted([x for x in lst if isinstance(x, dict) and x.get("titre")], key=lambda x: ordre.get(x.get("impact"), 3))[:10]
        if lst:
            db.set_reglage("friday:actus", json.dumps({"liste": lst, "heure": db.now_iso()[:16]}, ensure_ascii=False))
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='aucune actu lisible.' WHERE id=?", did)

    did = demandes.creer("bourse", "bourse:actus", "Actus qui touchent ton ETF",
                         demandes.entete("bourse") + PROMPT_ACTUS.format(donnees=_donnees_prompt()), apres)
    db.set_reglage("friday:actus:demande", str(did))
    return did


@router.post("/bourse/actus", response_class=HTMLResponse)
async def actus(request: Request) -> HTMLResponse:
    lancer_actus()
    return bloc_actus(request)


@router.get("/bourse/actus", response_class=HTMLResponse)
def bloc_actus(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/bourse_actus.html", **_ctx("1M"))


# --- API locale pour l'outil de Friday (modes/bourse/tools/etf.sh) ------------------------

@router.get("/api/bourse/etf", response_class=PlainTextResponse)
def api_etf(request: Request, periode: str = "1J") -> str:
    if (request.client is None or request.client.host not in ("127.0.0.1", "::1", "testclient")
            or "cf-connecting-ip" in request.headers or "x-forwarded-for" in request.headers):   # jamais via Cloudflare
        raise HTTPException(403)
    d = bourse.cours(periode if periode in PERIODES else "1J")
    if not d.ok:
        return f"Source : Yahoo Finance · indisponible ({d.erreur})"
    v = d.valeur
    pts = v["points"]
    lignes = [f"Source : Yahoo Finance · récupéré le {d.recupere_le[:16].replace('T', ' ')}{' (ancien : source en panne)' if d.perime else ''}",
              f"{v['nom']} ({v['symbole']}) · cours {v['prix']} {v['devise']} · maj {v['maj']}",
              f"Variation {periode} : {v['variation']:+.2f} %" if v["variation"] is not None else f"Variation {periode} : indisponible"]
    if pts:
        pas = max(1, len(pts) // 12)
        lignes.append("Points : " + " ; ".join(f"{t} {c}" for t, c in pts[::pas]))
    return "\n".join(lignes)
