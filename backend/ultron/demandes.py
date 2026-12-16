"""Demandes à Claude : lancées en arrière-plan, suivies par la page (HTMX), gardées en base.

Claude propose ; Léo valide. Toute modification passe par une « action » affichée en
récap avec un bouton Valider (jamais exécutée sans clic).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable

from . import claude, config, db

log = logging.getLogger("ultron.demandes")
_TACHES: set[asyncio.Task] = set()

PERSONAS = {"accueil": "ULTRON", "candidatures": "ULTRON", "foot": "VISION",
            "domotique": "JARVIS", "bourse": "FRIDAY", "veille": "ULTRON"}

ACTIONS_DOC = """
Si ta réponse implique une modification (planning, tâche, candidature, offre), ne la fais pas :
ajoute à la fin UN bloc ```action contenant une liste JSON d'actions proposées, que Léo validera.
Actions possibles :
- {"action":"tache_ajouter","libelle":"...","echeance":"Jeudi"}
- {"action":"evenement_ajouter","titre":"...","debut":"AAAA-MM-JJTHH:MM","fin":"","note":""}
- {"action":"evenement_deplacer","id":12,"debut":"AAAA-MM-JJTHH:MM"}   (événements perso seulement)
- {"action":"note_creneau","cle":"...","note":"..."}
- {"action":"offre_ajouter","url":"...","titre":"...","entreprise":"...","type":"Stage|Alternance","lieu":"...","correspondance":80,"colle":"...","bloque":"...","resume":"..."}
- {"action":"statut_candidature","entreprise":"...","statut":"Entretien|Refusé|Candidaté","date":"AAAA-MM-JJ","detail":"..."}
- {"action":"relance_faite","entreprise":"...","date":"AAAA-MM-JJ"}
Un brouillon de mail ou de message à copier : mets-le dans un bloc ```brouillon (Léo l'envoie lui-même).
""".strip()

LIBELLES_ACTION = {
    "tache_ajouter": "Tâche", "evenement_ajouter": "Planning perso", "evenement_deplacer": "Planning perso",
    "note_creneau": "Note de planning", "offre_ajouter": "Offre", "statut_candidature": "Candidature",
    "relance_faite": "Relance",
}


# --- Routage automatique (mode Auto de l'accueil) --------------------------

def router(question: str, choix: str = "auto") -> str:
    if choix in ("candidatures", "foot", "bourse", "domotique", "veille"):
        return choix
    s = question.lower()
    if re.search(r"\b(cve|faille|vuln[ée]rabilit|ransomware|ran[çc]ongiciel|zero[- ]day|exploit|cert-fr|anssi|cisa|veille|patch)", s):
        return "veille"
    if re.search(r"https?://", s) or re.search(r"relanc|candidat|offre|stage|alternance|lettre|entretien|excel|cv\b", s):
        return "candidatures"
    if re.search(r"\b(match|foot|ligue|but|vision|psg|lille|losc|marseille|om|lens|monaco|lyon|liverpool|city|"
                 r"chelsea|arsenal|bayern|barça|barca|real|atl[ée]tico|classement)\b", s):
        return "foot"
    if re.search(r"\b(etf|bourse|pea|msci|march[ée]s?|friday|action|nvidia|cours)\b", s):
        return "bourse"
    if re.search(r"\b(allume|[ée]teins|led|ampoule|clim|chauffage|t[ée]l[ée]|tv|lumi[èe]re|jarvis)\b", s):
        return "domotique"
    return "accueil"


# --- Cycle de vie ------------------------------------------------------------

def creer(mode: str, page: str, question: str, prompt: str,
          apres: Callable[[int, claude.Resultat], Awaitable[None]] | None = None) -> int:
    did = db.run("INSERT INTO demandes (mode, page, question, etapes) VALUES (?,?,?,?)",
                 mode, page, question, json.dumps(["Lecture de ta demande"], ensure_ascii=False))
    coro = _executer(did, mode, prompt, apres, claude.modele_pour(page, mode))
    try:
        t = asyncio.get_running_loop().create_task(coro)
        _TACHES.add(t)
        t.add_done_callback(_TACHES.discard)
    except RuntimeError:                       # appelé depuis une route synchrone (thread)
        if BOUCLE is None:
            raise
        asyncio.run_coroutine_threadsafe(coro, BOUCLE)
    return did


def creer_local(mode: str, page: str, question: str, reponse: str, erreur: bool = False) -> int:
    """Demande déjà terminée sans appel à Claude (ex. rien à trier) : même affichage que les autres."""
    return db.run("INSERT INTO demandes (mode, page, question, etapes, statut, reponse, duree_ms, fini_le) "
                  "VALUES (?,?,?,?,?,?,?,?)", mode, page, question, json.dumps([], ensure_ascii=False),
                  "erreur" if erreur else "fini", reponse, 0, db.now_iso())


BOUCLE: asyncio.AbstractEventLoop | None = None
_VERROU_EXCEL = asyncio.Lock()


def memoriser_boucle() -> None:
    global BOUCLE
    BOUCLE = asyncio.get_running_loop()


async def _executer(did: int, mode: str, prompt: str,
                    apres: Callable[[int, claude.Resultat], Awaitable[None]] | None, modele: str = "") -> None:
    async def etape(e: str) -> None:
        r = db.row("SELECT etapes FROM demandes WHERE id=?", did)
        et = json.loads(r["etapes"]) if r else []
        et.append(e)
        db.run("UPDATE demandes SET etapes=? WHERE id=?", json.dumps(et, ensure_ascii=False), did)

    try:
        if mode == "excel":                     # une écriture Excel à la fois
            async with _VERROU_EXCEL:
                res = await claude.lancer(mode, prompt, etape, modele)
        else:
            res = await claude.lancer(mode, prompt, etape, modele)
    except Exception as e:  # noqa: BLE001
        log.exception("demande %s", did)
        res = claude.Resultat(erreur=f"Erreur interne : {e}")
    statut = "erreur" if res.erreur else "fini"
    db.run("UPDATE demandes SET statut=?, reponse=?, duree_ms=?, fini_le=? WHERE id=?",
           statut, res.erreur or res.texte, res.duree_ms, db.now_iso(), did)
    if apres and not res.erreur:
        try:
            await apres(did, res)
        except Exception:  # noqa: BLE001
            log.exception("suite de la demande %s", did)


def lire(did: int) -> dict | None:
    d = db.row("SELECT * FROM demandes WHERE id=?", did)
    if not d:
        return None
    d["etapes"] = json.loads(d["etapes"] or "[]")
    d["persona"] = PERSONAS.get(d["mode"], "ULTRON")
    d["modele"] = claude.modele_pour(d["page"] or "", d["mode"] or "")
    texte, actions, brouillons = decouper(d["reponse"] or "") if d["statut"] == "fini" else ("", [], [])
    d["texte"], d["actions"], d["brouillons"] = texte, actions, brouillons
    d["faites"] = json.loads(db.reglage(f"actions:{did}", "[]"))
    return d


_BROUILLON = re.compile(r"```brouillon\s*\n(.*?)```", re.S)


def decouper(texte: str) -> tuple[str, list[dict], list[str]]:
    brouillons = [b.strip() for b in _BROUILLON.findall(texte)]
    texte = _BROUILLON.sub("", texte)
    texte, actions = claude.extraire_json(texte)
    actions = [a for a in actions if isinstance(a, dict) and a.get("action") in LIBELLES_ACTION]
    return texte, actions, brouillons


def marquer_faite(did: int, idx: int) -> None:
    faites = json.loads(db.reglage(f"actions:{did}", "[]"))
    if idx not in faites:
        faites.append(idx)
    db.set_reglage(f"actions:{did}", json.dumps(faites))


# --- Contexte injecté dans les prompts -------------------------------------

def entete(page: str) -> str:
    n = db.now_local()
    return (f"Nous sommes le {n:%A %d/%m/%Y}, il est {n:%H:%M} (heure de Paris). "
            f"Léo te parle depuis la page « {page} » d'Ultron.\n")


def contexte_accueil() -> dict:
    from .collectors import agenda
    jours, ec = agenda.semaine(db.now_local().date())
    return {
        "taches": db.rows("SELECT id, libelle, echeance, faite FROM taches ORDER BY faite, id DESC LIMIT 30"),
        "planning": [{"jour": j["date"].isoformat(),
                      "creneaux": [{k: c.get(k) for k in ("cle", "id", "titre", "debut", "fin", "source", "note")}
                                   for c in j["creneaux"]]} for j in jours],
        "planning_ecole": "disponible" if ec.ok else "indisponible (" + ec.erreur + ")",
        "relances": a_relancer(),
        "meteo_open_meteo": _meteo(),
    }


def _meteo() -> dict | str:
    from .collectors import meteo
    m = meteo.meteo()
    return {"recupere_le": m.recupere_le, **m.valeur} if m.ok else "indisponible"


def contexte_candidatures() -> dict:
    ex = db.row("SELECT lu_le, lignes FROM excel_lecture ORDER BY id DESC LIMIT 1")
    return {
        "excel_derniere_lecture": ex["lu_le"] if ex else "jamais",
        "excel_lignes": json.loads(ex["lignes"]) if ex else [],
        "offres": db.rows("SELECT id, titre, entreprise, type, lieu, statut, url, date_envoi FROM offres "
                          "WHERE statut NOT IN ('ignoree','expiree') ORDER BY id DESC LIMIT 30"),
        "relances": a_relancer(),
    }


def a_relancer() -> list[dict]:
    """Relances à faire : table relances + dates de relance lues dans l'Excel."""
    auj = db.now_local().date()
    out = []
    for r in db.rows("SELECT * FROM relances WHERE faite='' ORDER BY date_prevue"):
        out.append({"entreprise": r["entreprise"], "numero": r["numero"], "date": r["date_prevue"], "id": r["id"]})
    vus = {o["entreprise"].lower() for o in out}
    ex = db.row("SELECT lignes FROM excel_lecture ORDER BY id DESC LIMIT 1")
    for l in json.loads(ex["lignes"]) if ex else []:
        ent = str(l.get("entreprise", "")).strip()
        if not ent or ent.lower() in vus or "refus" in str(l.get("statut", "")).lower():
            continue
        for k in ("relance_2", "relance_1"):
            d = str(l.get(k) or "")
            if re.match(r"\d{4}-\d{2}-\d{2}", d) and not l.get(k + "_faite"):
                out.append({"entreprise": ent, "numero": int(k[-1]), "date": d[:10], "poste": l.get("poste", "")})
                break
    for o in out:
        jours = (date.fromisoformat(o["date"]) - auj).days
        o["retard"] = jours < 0
        o["dans"] = jours
    out.sort(key=lambda o: o["date"])
    return out


def prompt_libre(mode: str, page: str, question: str) -> str:
    base = entete(page)
    if mode == "accueil":
        ctx = contexte_accueil()
    elif mode == "candidatures":
        ctx = contexte_candidatures()
    elif mode == "veille":
        from .collectors import veille
        c, k, a = veille.cert_fr(), veille.kev(), veille.actus()
        ctx = {"actus": a.valeur[:20] if a.ok else "indisponible", "cert_fr": c.valeur[:12] if c.ok else "indisponible", "cisa_kev_recents": k.valeur if k.ok else "indisponible"}
    else:
        ctx = {}
    p = base
    if ctx:
        p += "Données d'Ultron (base locale, à jour) :\n```json\n" + json.dumps(ctx, ensure_ascii=False, default=str)[:30000] + "\n```\n"
    if mode in ("accueil", "candidatures"):
        p += ACTIONS_DOC + "\n"
    if mode == "candidatures" and config.EXCEL_URI:
        p += f"Identifiant OneDrive de l'Excel (lecture seule) : {config.EXCEL_URI}\n"
    p += "Réponds en français, court, avec la source et l'heure de chaque chiffre.\n\nQuestion de Léo : " + question
    return p


def expiration_avis(debut_iso: str) -> str:
    d = datetime.fromisoformat(debut_iso)
    return (d + timedelta(hours=3)).isoformat()
