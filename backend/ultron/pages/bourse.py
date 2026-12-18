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
    did_p = db.reglage("friday:pourquoi:demande")
    dp = demandes.lire(int(did_p)) if did_p else None
    pourquoi = _memo("friday:pourquoi")              # le dernier, avec sa date (le week-end : celui de vendredi)
    if pourquoi and pourquoi.get("points") and isinstance(pourquoi["points"][0], str):
        pourquoi["points"] = [{"titre": p, "detail": ""} for p in pourquoi["points"]]   # ancien format
    return {"periode": periode, "periodes": PERIODES, "c": bourse.cours(periode), "j": bourse.cours("1J"),
            "pourquoi": pourquoi, "today": db.now_iso()[:10], "dp": dp if dp and dp["statut"] != "fini" else None, "compo": COMPOSITION,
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


PROMPT_POURQUOI = """Explique à Léo pourquoi son ETF (PEA, MSCI World) a bougé aujourd'hui, à la clôture. Données d'Ultron :
{donnees}
Cherche les actus du jour (WebSearch) qui expliquent le mouvement, et garde seulement les 5 plus importantes pour son ETF
(marchés américains, grandes valeurs tech, euro/dollar, taux, Europe, politique…). Explique, ne prévois rien, ne conseille rien.
Réponds UNIQUEMENT par un bloc ```json :
{{"phrase":"ce qui s'est passé aujourd'hui en 1 phrase (30 mots maximum)",
 "points":[{{"titre":"le fait, en 10 mots maximum","detail":"2 ou 3 phrases : ce qui s'est passé et en quoi ça touche son ETF","source":"site","lien":"https://..."}}]}}
Exactement 5 points, du plus important au moins important.
Si le cours du jour est indisponible, mets "phrase":"Cours du jour indisponible." et points vide."""


def lancer_pourquoi() -> int:
    async def apres(did: int, res: claude.Resultat) -> None:
        v = claude.premier_json(res.texte)
        if isinstance(v, dict) and v.get("phrase"):
            v["points"] = [{"titre": str(p.get("titre", ""))[:120], "detail": str(p.get("detail", ""))[:600],
                            "source": str(p.get("source", ""))[:60], "lien": str(p.get("lien", ""))[:300]}
                           for p in (v.get("points") or []) if isinstance(p, dict) and p.get("titre")][:5]
            v.update(jour=db.now_iso()[:10], heure=db.now_iso()[11:16], etapes=res.etapes)
            db.set_reglage("friday:pourquoi", json.dumps(v, ensure_ascii=False))
            from .. import notifs
            notifs.bourse_prete(v["phrase"])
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
