"""Football : API ESPN non officielle (sans clé). Testée depuis le CT 106 le 15/12."""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from .. import config
from . import Donnee, get_json, obtenir

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
V2 = "https://site.api.espn.com/apis/v2/sports/soccer"

LIGUES = {
    "fra.1": "Ligue 1", "eng.1": "Premier League", "esp.1": "Liga", "ger.1": "Bundesliga",
    "ita.1": "Serie A", "uefa.champions": "Ligue des champions",
    "uefa.europa": "Europa League", "uefa.europa.conf": "Conference League",
}
COURT = {"fra.1": "Ligue 1", "eng.1": "Premier L.", "esp.1": "Liga", "ger.1": "Bundesliga",
         "ita.1": "Serie A", "uefa.champions": "Champions", "uefa.europa": "Europa",
         "uefa.europa.conf": "Conference"}
CHAMPIONNATS_ACCUEIL = ["fra.1", "eng.1", "esp.1", "ger.1"]
COUPES = ["uefa.champions", "uefa.europa", "uefa.europa.conf"]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("-", " ")


def suivis() -> dict:
    """config/equipes.yaml : {ligue: [équipes]} + coupes."""
    f = config.CONFIG_DIR / "equipes.yaml"
    data = yaml.safe_load(Path(f).read_text(encoding="utf-8")) if f.exists() else {}
    champ = {k: v.get("equipes", []) for k, v in (data.get("championnats") or {}).items()}
    return {"championnats": champ, "coupes": data.get("coupes_europe") or COUPES}


def est_suivie(nom: str) -> bool:
    """Par mots entiers : « Lens » trouve « RC Lens », mais « Aris » ne trouve plus « Paris »."""
    n = set(norm(nom).replace(".", " ").split())
    for eqs in suivis()["championnats"].values():
        for e in eqs:
            mots = set(norm(e).split())
            if mots and mots <= n:
                return True
    return False


def competitions_page() -> list[str]:
    """Compétitions de la page Football : championnats suivis + coupes d'Europe."""
    s = suivis()
    return list(s["championnats"].keys()) + [c for c in s["coupes"] if c in LIGUES]


# --- Matchs ---------------------------------------------------------------

def _score(v) -> str:
    if isinstance(v, dict):
        return str(v.get("displayValue", v.get("value", "")))
    return "" if v is None else str(v)


def _equipe(c: dict) -> dict:
    t = c.get("team", {})
    return {
        "id": str(t.get("id", "")), "nom": t.get("displayName") or t.get("name", "?"),
        "court": t.get("shortDisplayName") or t.get("displayName", "?"),
        "abbr": t.get("abbreviation", "")[:3],
        "couleur": "#" + (t.get("color") or "8D96A3"),
        "logo": t.get("logo", ""),
        "score": _score(c.get("score")), "gagnant": bool(c.get("winner")),
        "forme": c.get("form", ""),
        "domicile": c.get("homeAway") == "home",
    }


def nom_ligue(ligue: str) -> str:
    """Nom lisible : liste connue, sinon nom donné par ESPN (gardé en base), sinon le code."""
    if not ligue or ligue in LIGUES:
        return LIGUES.get(ligue, "")
    from .. import db
    return db.reglage(f"espn:nom:{ligue}") or ligue.split(".", 1)[-1].replace("_", " ").capitalize()


def _match(e: dict, ligue: str) -> dict:
    comp = e["competitions"][0]
    eqs = sorted((_equipe(c) for c in comp.get("competitors", [])), key=lambda x: not x["domicile"])
    st = comp.get("status", {}).get("type", {})
    debut = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(config.TZ)
    return {
        "id": str(e["id"]), "ligue": ligue, "ligue_nom": nom_ligue(ligue),
        "debut": debut.isoformat(), "dom": eqs[0] if eqs else {}, "ext": eqs[1] if len(eqs) > 1 else {},
        "etat": st.get("state", "pre"),            # pre / in / post
        "statut": st.get("shortDetail", ""),
        "suivi": any(est_suivie(x["nom"]) for x in eqs),
    }


def _evenements(url: str) -> list[dict]:
    d = get_json(url)
    if "events" not in d:                       # ESPN répond {"code":400,...} sur une requête refusée
        raise RuntimeError(d.get("message", "réponse ESPN inattendue"))
    return d["events"]


def matchs(ligue: str, jour: date) -> Donnee:
    """Matchs d'une ligue pour UN jour (ESPN refuse les plages de dates)."""
    cle = f"espn:sb:{ligue}:{jour:%Y%m%d}"
    auj = datetime.now(config.TZ).date()
    ttl = 300 if jour == auj else 1800 if jour > auj else 6 * 3600
    url = f"{SITE}/{ligue}/scoreboard?dates={jour:%Y%m%d}"
    return obtenir(cle, ttl, "ESPN", lambda: [_match(e, ligue) for e in _evenements(url)])


def _ligue_de(mid: str) -> str:
    """Code ESPN de la compétition d'un match vu dans le tableau « toutes compétitions »."""
    def charger() -> dict:
        lg = get_json(f"{SITE}/all/summary?event={mid}").get("header", {}).get("league", {}) or {}
        return {"slug": lg.get("slug", ""), "nom": lg.get("shortName") or lg.get("name", "")}
    d = obtenir(f"espn:lg:{mid}", 30 * 86400, "ESPN", charger)
    if not d.ok or not d.valeur.get("slug"):
        return ""
    if d.valeur["nom"] and d.valeur["slug"] not in LIGUES:
        from .. import db
        if db.reglage(f"espn:nom:{d.valeur['slug']}") != d.valeur["nom"]:
            db.set_reglage(f"espn:nom:{d.valeur['slug']}", d.valeur["nom"])
    return d.valeur["slug"]


def ids_suivis() -> set[str]:
    """Identifiants ESPN de mes équipes (classements de leurs championnats). Par identifiant et pas par nom :
    sinon les équipes féminines (PSG, Real…), les réserves ou l'Aris (« pARIS ») passeraient aussi."""
    out = set()
    for lg in suivis()["championnats"]:
        d = classement(lg)
        for r in (d.valeur or []) if d.ok else []:
            if est_suivie(r["equipe"]):
                out.add(str(r["id"]))
    return out


def matchs_toutes(jour: date) -> Donnee:
    """Tous les matchs du jour, toutes compétitions (coupes nationales, Intercontinentale…). Ligue non résolue."""
    cle = f"espn:sb:all:{jour:%Y%m%d}"
    auj = datetime.now(config.TZ).date()
    ttl = 300 if jour == auj else 3600 if jour > auj else 6 * 3600
    return obtenir(cle, ttl, "ESPN", lambda: [_match(e, "") for e in _evenements(f"{SITE}/all/scoreboard?dates={jour:%Y%m%d}")])


def resoudre(m: dict) -> dict | None:
    """Donne sa vraie compétition à un match du tableau « toutes compétitions »."""
    if m.get("ligue"):
        return m
    lg = _ligue_de(m["id"])
    return dict(m, ligue=lg, ligue_nom=nom_ligue(lg)) if lg else None


def matchs_periode(ligues: list[str], debut: date, jours: int, autres: bool = False) -> tuple[list[dict], Donnee]:
    """Tous les matchs de plusieurs ligues sur N jours : une requête par ligue et par jour, en parallèle.
    autres=True : ajoute les matchs de mes équipes dans les autres compétitions (Coupe du Roi, Intercontinentale…)."""
    from concurrent.futures import ThreadPoolExecutor
    taches = [(lg, debut + timedelta(days=k)) for lg in ligues for k in range(jours)]
    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(lambda t: matchs(*t), taches))
        extra = list(ex.map(matchs_toutes, [debut + timedelta(days=k) for k in range(jours)])) if autres else []
    tous: list[dict] = []
    derniere = Donnee(source="ESPN")
    for d in res:
        if d.ok:
            tous += d.valeur
            derniere = d
        elif not derniere.ok:
            derniere = d
    vus = {m["id"] for m in tous}
    ids = ids_suivis() if extra else set()
    for d in extra:
        for m in (d.valeur or []) if d.ok else []:
            if {m["dom"].get("id"), m["ext"].get("id")} & ids and m["id"] not in vus:
                m = resoudre(m)
                if m:
                    tous.append(m)
                    vus.add(m["id"])
    tous.sort(key=lambda m: m["debut"])
    return tous, derniere


def prochains_suivis(ligues: list[str], jours: int = 14) -> list[dict]:
    """Prochains matchs (pas encore joués) des équipes suivies, toutes ligues confondues."""
    ms, _ = matchs_periode(ligues, datetime.now(config.TZ).date(), jours, autres=True)
    return [m for m in ms if m["suivi"] and m["etat"] != "post"]


def semaine_de_coupe(jour: date) -> bool:
    """Vrai si des matchs de coupe d'Europe ont lieu dans les 7 jours."""
    ms, _ = matchs_periode(COUPES, jour, 7)
    return any(m["suivi"] for m in ms)


# --- Classement -------------------------------------------------------------

def phase_de_ligue(ligue: str) -> bool:
    """Coupe d'Europe : vrai tant qu'on est en phase de ligue (sinon le classement n'a plus d'intérêt)."""
    if ligue not in COUPES:
        return True
    d = obtenir(f"espn:phase:{ligue}", 6 * 3600, "ESPN",
                lambda: get_json(f"{SITE}/{ligue}/scoreboard")["leagues"][0]["season"]["type"]["name"])
    return not d.ok or "league" in str(d.valeur).lower()


def classement(ligue: str) -> Donnee:
    def charger() -> list[dict]:
        d = get_json(f"{V2}/{ligue}/standings")
        lignes = []
        for groupe in d.get("children", []) or [d]:
            for en in groupe.get("standings", {}).get("entries", []):
                s = {x["name"]: x.get("displayValue", "") for x in en.get("stats", [])}
                note = (en.get("note") or {}).get("description", "")
                lignes.append({
                    "rang": int(s.get("rank") or 0) or len(lignes) + 1,
                    "equipe": en["team"].get("displayName", "?"),
                    "court": en["team"].get("shortDisplayName") or en["team"].get("displayName", "?"),
                    "id": str(en["team"].get("id", "")),
                    "pts": s.get("points", ""), "j": s.get("gamesPlayed", ""),
                    "v": s.get("wins", ""), "n": s.get("ties", ""), "d": s.get("losses", ""),
                    "diff": s.get("pointDifferential", ""), "note": note,
                    "zone": zone(note), "suivi": est_suivie(en["team"].get("displayName", "")),
                })
        lignes.sort(key=lambda x: x["rang"])
        return lignes
    return obtenir(f"espn:st:{ligue}", 1800, "ESPN", charger)


def zone(note: str) -> str:
    n = note.lower()
    if "champions" in n:
        return "LDC"
    if "conference" in n:
        return "Conf."
    if "europa" in n:
        return "Europa"
    if "round of 16" in n or "8" in n and "final" in n:
        return "8es"
    if "playoff" in n or "knockout" in n:
        return "Barrages"
    if "relegat" in n:
        return "Relég."
    return ""


def places_europeennes(ligue: str) -> Donnee:
    d = classement(ligue)
    if d.ok:
        d = Donnee([r for r in d.valeur if r["zone"] in ("LDC", "Europa", "Conf.")], d.source,
                   d.recupere_le, True, d.perime)
    return d


# --- Détail d'une équipe / d'un match -------------------------------------

def calendrier_equipe(ligue: str, team_id: str) -> Donnee:
    def charger() -> dict:
        base = f"{SITE}/{ligue}/teams/{team_id}/schedule"
        evs = {}
        for url in (base, base + "?fixture=true"):
            for e in get_json(url).get("events", []):
                evs[e["id"]] = e
        joues, avenir = [], []
        for e in sorted(evs.values(), key=lambda e: e["date"]):
            m = _match(e, ligue)
            (joues if m["etat"] == "post" else avenir).append(m)
        forme = []
        for m in joues[-5:]:
            moi = m["dom"] if m["dom"]["id"] == team_id else m["ext"]
            lui = m["ext"] if moi is m["dom"] else m["dom"]
            forme.append("V" if moi.get("gagnant") else "D" if lui.get("gagnant") else "N")
        return {"joues": joues[-5:], "avenir": avenir[:3], "forme": forme}
    return obtenir(f"espn:cal:{ligue}:{team_id}", 900, "ESPN", charger)


def resume_match(ligue: str, match_id: str, termine: bool = False) -> Donnee:
    def charger() -> dict:
        d = get_json(f"{SITE}/{ligue}/summary?event={match_id}")
        equipes = []
        for t in (d.get("boxscore") or {}).get("teams", []):
            s = {x["name"]: x.get("displayValue", "") for x in t.get("statistics", [])}
            equipes.append({"nom": t["team"].get("displayName", "?"), "id": str(t["team"].get("id", "")), "tirs": s.get("totalShots"),
                            "cadres": s.get("shotsOnTarget"), "possession": s.get("possessionPct")})
        comp = (d.get("header") or {}).get("competitions", [{}])[0]
        return {"equipes": equipes, "etat": comp.get("status", {}).get("type", {}).get("state", "")}
    return obtenir(f"espn:sum:{match_id}", 7 * 86400 if termine else 300, "ESPN", charger)


def trouver_match(texte: str, jours: int = 10) -> list[dict]:
    """« Autre match » : cherche un match dans toutes les ligues couvertes."""
    mots = [norm(m) for m in texte.replace("–", " ").replace("-", " ").replace(" vs ", " ").split() if len(m) > 2]
    if not mots:
        return []
    debut = datetime.now(config.TZ).date() - timedelta(days=1)
    tous, _ = matchs_periode(list(LIGUES), debut, jours)
    ids = {m["id"] for m in tous}
    for k in range(jours):
        d = matchs_toutes(debut + timedelta(days=k))
        tous += [m for m in (d.valeur or []) if d.ok and m["id"] not in ids]
    score = []
    for m in tous:
        noms = norm(m["dom"].get("nom", "") + " " + m["ext"].get("nom", ""))
        n = sum(1 for w in mots if w in noms)
        if n:
            score.append((n, m))
    score.sort(key=lambda x: (-x[0], x[1]["debut"]))
    return [r for r in (resoudre(m) for _, m in score[:5]) if r]
