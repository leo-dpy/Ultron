"""Candidatures : démarchage (entreprises où proposer sa candidature), suivi (Excel = seule source), chat.

Règles : l'Excel n'est jamais supprimé ni recréé ; Ultron n'envoie aucun mail et ne touche jamais LinkedIn ;
toute écriture passe par un récap validé par Léo. Après chaque écriture réussie, Ultron met à jour sa propre
copie de l'Excel (en base) sans le relire. « Actualiser » relit l'Excel, pour quand Léo l'a modifié à la main.
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse

from .. import claude, config, db, demandes

router = APIRouter()
URL = re.compile(r"https?://\S+")
DOMAINES = ("Cyber", "Réseau", "ESN", "Éditeur", "DSI")
STATUTS_E = {"a_contacter": "À contacter", "contactee": "Contactée", "candidatee": "Candidature envoyée"}


def _web():
    from .. import web
    return web


def cle(entreprise: str) -> str:
    return re.sub(r"\s+", " ", (entreprise or "").strip().lower())


def _fr(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if re.match(r"\d{4}-\d{2}-\d{2}", iso or "") else (iso or "")


# --- CV ---------------------------------------------------------------------------

def cv_texte() -> str:
    f = config.CV_DIR / "cv.txt"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def cv_info() -> dict | None:
    fichiers = [f for f in config.CV_DIR.glob("cv.*") if f.suffix != ".txt"] or list(config.CV_DIR.glob("cv.txt"))
    if not fichiers:
        return None
    f = fichiers[0]
    return {"nom": f.name, "date": date.fromtimestamp(f.stat().st_mtime), "lisible": bool(cv_texte().strip())}


def _extraire_texte(chemin: Path) -> str:
    ext = chemin.suffix.lower()
    if ext in (".txt", ".md"):
        return chemin.read_text(encoding="utf-8", errors="replace")
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(str(chemin)).pages)
    if ext == ".docx":
        with zipfile.ZipFile(chemin) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
        return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))
    return ""


@router.post("/candidatures/cv", response_class=HTMLResponse)
async def cv_remplacer(fichier: UploadFile = File(...)) -> HTMLResponse:
    ext = Path(fichier.filename or "").suffix.lower()
    if ext not in (".pdf", ".docx", ".txt", ".md"):
        return HTMLResponse(_web().toast("Format refusé : PDF, DOCX, TXT ou MD."))
    contenu = await fichier.read()
    if len(contenu) > 10 * 1024 * 1024:
        return HTMLResponse(_web().toast("Fichier trop lourd (10 Mo max)."))
    for ancien in config.CV_DIR.glob("cv.*"):
        ancien.unlink()                                   # un seul CV actif
    dest = config.CV_DIR / f"cv{ext}"
    dest.write_bytes(contenu)
    try:
        texte = _extraire_texte(dest)
    except Exception:  # noqa: BLE001
        texte = ""
    if ext != ".txt":
        (config.CV_DIR / "cv.txt").write_text(texte, encoding="utf-8")
    resp = HTMLResponse(_web().toast("CV remplacé" + ("" if texte.strip() else " · texte illisible, Ultron ne pourra pas s'en servir")))
    resp.headers["HX-Refresh"] = "true"
    return resp


# --- Copie de l'Excel (en base) -------------------------------------------------------

def excel() -> tuple[list[dict], str]:
    r = db.row("SELECT lu_le, lignes FROM excel_lecture ORDER BY id DESC LIMIT 1")
    return (json.loads(r["lignes"]), r["lu_le"]) if r else ([], "")


def _garder_copie(lignes: list[dict], quand: str) -> None:
    """Une seule copie : la nouvelle remplace l'ancienne."""
    db.run("INSERT INTO excel_lecture (lu_le, lignes) VALUES (?,?)", quand, json.dumps(lignes, ensure_ascii=False))
    db.run("DELETE FROM excel_lecture WHERE id <> (SELECT max(id) FROM excel_lecture)")
    from .. import menage
    menage.purger_chats()                                  # une candidature refusée : son chat part tout de suite


def copie_appliquer(ops: list[dict]) -> None:
    """Reporte dans la copie ce qu'Ultron vient d'écrire dans l'Excel (mêmes règles que excel_maj)."""
    lignes, lu_le = excel()
    for o in ops:
        t = o.get("op")
        if t == "ajouter":
            l = o["ligne"]
            lignes.append({"feuille": o["feuille"], "entreprise": l.get("entreprise", ""), "poste": l.get("poste", ""),
                           "lieu": l.get("lieu", ""), "statut": "Candidaté", "date_candidature": l.get("date", ""),
                           "relance_1": l.get("relance_1", ""), "relance_1_faite": False,
                           "relance_2": l.get("relance_2", ""), "relance_2_faite": False,
                           "contact": "", "reponse": "", "lien": l.get("lien", "")})
            continue
        ligne = next((x for x in reversed(lignes) if cle(x.get("entreprise", "")) == cle(o.get("entreprise", ""))), None)
        if not ligne:
            continue
        quand = str(o.get("date") or db.now_iso()[:10])[:10]
        if t == "statut":
            ligne["statut"] = o.get("statut", "")
            if o.get("statut") == "Refusé":
                ligne["reponse"] = f"Refus ({_fr(quand)})"
        elif t == "relance":
            for n in (1, 2, 3):
                if not ligne.get(f"relance_{n}_faite"):
                    ligne[f"relance_{n}"], ligne[f"relance_{n}_faite"] = quand, True
                    if ligne.get("statut") == "Candidaté":
                        ligne["statut"] = "Relancé"
                    break
    _garder_copie(lignes, lu_le or db.now_iso())


# --- Mes candidatures (Excel) ------------------------------------------------------

def _statut_affiche(statut: str, retard: bool) -> str:
    s = (statut or "").lower()
    if "refus" in s:
        return "Refusé"
    if "entretien" in s:
        return "Entretien"
    if retard:
        return "Retard"
    return "Candidaté" if s else "?"


def mes_candidatures() -> list[dict]:
    """Uniquement l'Excel (sa copie en base)."""
    lignes, _ = excel()
    retards = {cle(r["entreprise"]) for r in demandes.a_relancer() if r["retard"]}
    out = []
    for l in lignes:
        ent = str(l.get("entreprise", "")).strip()
        if not ent:
            continue
        k = cle(ent)
        c = {"cle": k, "entreprise": ent, "poste": l.get("poste", ""), "lieu": l.get("lieu", ""),
             "statut": _statut_affiche(l.get("statut", ""), k in retards), "excel": l, "refus_le": ""}
        if c["statut"] == "Refusé":                          # date du refus (« Refus (16/12/2026) » dans l'Excel)
            t = str(l.get("reponse", ""))
            mo = re.search(r"(\d{2})/(\d{2})/\d{4}", t) or re.search(r"\d{4}-(\d{2})-(\d{2})", t)
            if mo:
                c["refus_le"] = f"{mo.group(1)}/{mo.group(2)}" if "/" in mo.group(0) else f"{mo.group(2)}/{mo.group(1)}"
        out.append(c)
    ordre = {"Retard": 0, "Entretien": 1, "Candidaté": 2, "?": 3, "Refusé": 4}
    out.sort(key=lambda c: ordre.get(c["statut"], 3))
    return out


def etapes(c: dict) -> list[tuple[str, str, bool]]:
    ex = c.get("excel") or {}
    envoi = ex.get("date_candidature") or ""
    out = [("Envoi", _jj(envoi) or "—", bool(envoi))]
    for n in (1, 2):
        d = ex.get(f"relance_{n}") or ""
        faite = bool(ex.get(f"relance_{n}_faite"))
        en_retard = d and not faite and d < db.now_local().date().isoformat()
        out.append((f"Relance {n}", (_jj(d) + (" !" if en_retard else "")) if d else "—", faite))
    rep = ex.get("reponse") or ("refus" if "refus" in str(ex.get("statut", "")).lower() else "")
    out.append(("Réponse", rep or "—", bool(rep)))
    return out


def _jj(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}" if re.match(r"\d{4}-\d{2}-\d{2}", iso or "") else (iso or "")


# --- Démarchage : entreprises ------------------------------------------------------

def entreprises(statut: str = "") -> list[dict]:
    if statut:
        return db.rows("SELECT * FROM entreprises WHERE statut=? ORDER BY nom COLLATE NOCASE", statut)
    return db.rows("SELECT * FROM entreprises WHERE statut IN ('a_contacter','contactee') "
                   "ORDER BY statut='contactee', nom COLLATE NOCASE")


def entreprise(eid: int) -> dict | None:
    e = db.row("SELECT * FROM entreprises WHERE id=?", eid)
    if e:
        e["statut_affiche"] = STATUTS_E.get(e["statut"], e["statut"])
    return e


def _ctx(sel: str = "", onglet: str = "a_contacter") -> dict:
    cands = mes_candidatures()
    _, lu_le = excel()
    onglet = onglet if onglet in ("a_contacter", "contactee") else "a_contacter"
    choix = None
    if sel.startswith("e") and sel[1:].isdigit():
        e = entreprise(int(sel[1:]))
        choix = {"type": "entreprise", "e": e} if e else None
    if not choix and cands:
        c = next((x for x in cands if x["cle"] == sel), None) or next((x for x in cands if x["statut"] != "Refusé"), cands[0])
        choix = {"type": "cand", "c": c}
    n = {r["statut"]: r["n"] for r in db.rows("SELECT statut, count(*) n FROM entreprises GROUP BY statut")}
    return {"cands": cands, "lu_le": lu_le, "choix": choix, "cv": cv_info(), "onglet": onglet,
            "entreprises": entreprises(onglet), "n_e": n, "dem_liste": _liste_en_cours(),
            "excel_ok": bool(config.EXCEL_URI), "ecriture": config.EXCEL_WRITE, "statuts_e": STATUTS_E}


@router.get("/candidatures", response_class=HTMLResponse)
def page(request: Request, sel: str = "", onglet: str = "a_contacter") -> HTMLResponse:
    ctx = _ctx(sel, onglet)
    if ctx["choix"]:
        ctx.update(_fiche(ctx["choix"]))
    return _web().page(request, "candidatures.html", active="candidatures", persona="ULTRON", mode="candidatures", **ctx)


def _fiche(choix: dict) -> dict:
    if choix["type"] == "cand":
        c = choix["c"]
        return {"c": c, "etapes": etapes(c), "messages": chat_messages(c["cle"])}
    e = choix["e"]
    return {"e": e, "messages": chat_messages(cle(e["nom"]))}


@router.get("/candidatures/demarchage", response_class=HTMLResponse)
def bloc_demarchage(request: Request, onglet: str = "a_contacter") -> HTMLResponse:
    return _web().fragment(request, "partials/cand_demarchage.html", **_ctx(onglet=onglet))


@router.get("/candidatures/liste", response_class=HTMLResponse)
def bloc_liste(request: Request, sel: str = "") -> HTMLResponse:
    return _web().fragment(request, "partials/cand_liste.html", **_ctx(sel))


@router.get("/candidatures/fiche/{k}", response_class=HTMLResponse)
def fiche(request: Request, k: str) -> HTMLResponse:
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if not c:
        return HTMLResponse('<div class="sub">Candidature introuvable.</div>')
    resp = _web().fragment(request, "partials/cand_fiche.html", **_fiche({"type": "cand", "c": c}), cv=cv_info())
    resp.headers["HX-Trigger-After-Settle"] = json.dumps({"ultron-sel": k})
    return resp


@router.get("/candidatures/entreprise/{eid}", response_class=HTMLResponse)
def fiche_entreprise(request: Request, eid: int) -> HTMLResponse:
    e = entreprise(eid)
    if not e:
        return HTMLResponse('<div class="sub">Entreprise introuvable.</div>')
    resp = _web().fragment(request, "partials/cand_entreprise.html", **_fiche({"type": "entreprise", "e": e}), cv=cv_info())
    resp.headers["HX-Trigger-After-Settle"] = json.dumps({"ultron-sel": f"e{eid}"})
    return resp


def _rafraichir(resp: HTMLResponse) -> HTMLResponse:
    resp.headers["HX-Trigger"] = json.dumps({"ultron-demarchage": "", "ultron-maj": ""})
    return resp


@router.post("/candidatures/entreprise/{eid}/statut", response_class=HTMLResponse)
def statut_entreprise(request: Request, eid: int, statut: str = Form(...)) -> HTMLResponse:
    e = entreprise(eid)
    if not e or statut not in ("a_contacter", "contactee"):
        return HTMLResponse("")
    db.run("UPDATE entreprises SET statut=?, maj_le=datetime('now') WHERE id=?", statut, eid)
    return _rafraichir(fiche_entreprise(request, eid))


@router.post("/candidatures/entreprise/{eid}/ignorer", response_class=HTMLResponse)
def ignorer_entreprise(eid: int) -> HTMLResponse:
    """Ignorée : le chat et les infos partent ; seul le nom reste, pour ne plus la proposer."""
    e = entreprise(eid)
    if not e:
        return HTMLResponse("")
    db.run("DELETE FROM messages WHERE candidature=?", cle(e["nom"]))
    db.run("UPDATE entreprises SET statut='ignoree', domaine='', ville='', site='', maj_le=datetime('now') WHERE id=?", eid)
    resp = HTMLResponse(_web().toast(f"{e['nom']} ignorée : elle ne sera plus proposée"))
    resp.headers["HX-Trigger"] = json.dumps({"ultron-demarchage": ""})
    resp.headers["HX-Redirect"] = "/candidatures"
    return resp


@router.get("/candidatures/entreprise/{eid}/recap", response_class=HTMLResponse)
def recap_candidature(request: Request, eid: int, poste: str = "", type_: str = "Alternance", lien: str = "") -> HTMLResponse:
    e = entreprise(eid)
    auj = db.now_local().date()
    return _web().fragment(request, "partials/cand_recap.html", e=e, auj=auj, poste=poste, type_=type_, lien=lien,
                           r1=auj + timedelta(days=7), r2=auj + timedelta(days=14), ecriture=config.EXCEL_WRITE)


@router.post("/candidatures/entreprise/{eid}/candidater", response_class=HTMLResponse)
def candidater(request: Request, eid: int, poste: str = Form(""), type_: str = Form("Alternance"), lien: str = Form("")) -> HTMLResponse:
    """Après le récap validé : ligne ajoutée à l'Excel, relances prévues écrites dedans."""
    e = entreprise(eid)
    if not e:
        return HTMLResponse("")
    auj = db.now_local().date()
    r1, r2 = auj + timedelta(days=7), auj + timedelta(days=14)
    feuille = "Stages" if type_ == "Stage" else "Alternances"
    ligne = {"entreprise": e["nom"], "poste": poste.strip()[:160] or f"{type_} (candidature spontanée)", "date": auj.isoformat(),
             "relance_1": r1.isoformat(), "relance_2": r2.isoformat(), "lien": lien.strip()[:300], "lieu": e["ville"]}
    db.run("UPDATE entreprises SET statut='candidatee', maj_le=datetime('now') WHERE id=?", eid)
    k = cle(e["nom"])
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "recap",
           f"Candidature envoyée le {auj:%d/%m}. Relances prévues : {r1:%d/%m} et {r2:%d/%m}.")
    suite = ecrire_excel([{"op": "ajouter", "feuille": feuille, "ligne": ligne}], e["nom"], k)
    resp = HTMLResponse(_web().toast("Candidature enregistrée" + suite))
    resp.headers["HX-Redirect"] = f"/candidatures?sel=e{eid}"
    return resp


PROMPT_LISTE = """Léo, étudiant en cybersécurité (Ynov, B2), cherche une alternance (septembre 2027) ou un stage (juin 2027).
Il démarche lui-même les entreprises sur LinkedIn : il lui faut une liste de NOMS d'entreprises où proposer sa candidature.
Zone : métropole lilloise (Lille, Villeneuve-d'Ascq, Roubaix, Tourcoing, Marcq-en-Barœul, Lesquin…) et Valenciennois / Douaisis
(Valenciennes, Douai, Orchies…). Aucune porte fermée : cybersécurité, réseau et infrastructure, ESN et conseil, éditeurs et
hébergeurs, intégrateurs et infogérance, et grandes entreprises de la région qui ont un service informatique (DSI).
Cherche sur le web (WebSearch, jamais LinkedIn). Donne seulement des entreprises réelles, avec un site ou une implantation
vérifiable dans la zone. {focus}
Exclus celles-ci, déjà connues : {deja}.
Réponds UNIQUEMENT par un bloc ```json : liste d'au plus 25 objets
{{"nom":"...","domaine":"Cyber|Réseau|ESN|Éditeur|DSI","ville":"...","site":"https://..."}}"""


def _liste_en_cours() -> dict | None:
    did = db.reglage("demarchage:demande")
    d = demandes.lire(int(did)) if did and did.isdigit() else None
    return d if d and d["statut"] != "fini" else None


def lancer_liste(domaine: str = "") -> int:
    deja = sorted({r["nom"] for r in db.rows("SELECT nom FROM entreprises")} | {c["entreprise"] for c in mes_candidatures()})
    focus = f"Cette fois, concentre-toi sur le domaine « {domaine} »." if domaine in DOMAINES else ""

    async def apres(did: int, res: claude.Resultat) -> None:
        val = claude.premier_json(res.texte)
        lst = val if isinstance(val, list) else []
        connus = {cle(n) for n in deja}
        n = 0
        for x in lst:
            if not isinstance(x, dict) or not str(x.get("nom", "")).strip():
                continue
            nom = str(x["nom"]).strip()[:80]
            if cle(nom) in connus:
                continue
            dom = x.get("domaine") if x.get("domaine") in DOMAINES else ""
            site = str(x.get("site", ""))[:200]
            db.run("INSERT OR IGNORE INTO entreprises (nom, cle, domaine, ville, site) VALUES (?,?,?,?,?)",
                   nom, cle(nom), dom, str(x.get("ville", ""))[:60], site if site.startswith("http") and "linkedin" not in site else "")
            connus.add(cle(nom))
            n += 1
        db.run("UPDATE demandes SET reponse=? WHERE id=?", f"{n} entreprise(s) ajoutée(s) à la liste.", did)

    did = demandes.creer("candidatures", "demarchage", "Compléter la liste des entreprises",
                         demandes.entete("candidatures") + PROMPT_LISTE.format(focus=focus, deja=", ".join(deja) or "aucune"), apres)
    db.set_reglage("demarchage:demande", str(did))
    return did


@router.post("/candidatures/completer", response_class=HTMLResponse)
def completer(request: Request, domaine: str = Form("")) -> HTMLResponse:
    if not _liste_en_cours():
        lancer_liste(domaine)
    return bloc_demarchage(request)


@router.post("/candidatures/entreprise/ajouter", response_class=HTMLResponse)
def ajouter_entreprise(request: Request, nom: str = Form(...), domaine: str = Form(""), ville: str = Form("")) -> HTMLResponse:
    """Ajout à la main (une entreprise vue ailleurs)."""
    nom = nom.strip()[:80]
    if nom:
        db.run("INSERT INTO entreprises (nom, cle, domaine, ville) VALUES (?,?,?,?) "
               "ON CONFLICT(cle) DO UPDATE SET statut='a_contacter', maj_le=datetime('now')",
               nom, cle(nom), domaine if domaine in DOMAINES else "", ville.strip()[:60])
    return bloc_demarchage(request)


# --- Actualiser : relire l'Excel (lecture seule, seulement à la demande) ----------------

PROMPT_EXCEL = """Lis l'Excel « Suivi de Candidatures.xlsx » de Léo sur OneDrive, en LECTURE SEULE (n'écris rien).
{ou}
Lis les feuilles « Stages » et « Alternances ». Pour chaque ligne remplie, donne un objet JSON :
{{"feuille":"Stages","ligne":3,"entreprise":"...","poste":"...","lieu":"...","statut":"...","date_candidature":"AAAA-MM-JJ",
 "relance_1":"AAAA-MM-JJ","relance_1_faite":false,"relance_2":"AAAA-MM-JJ","relance_2_faite":false,"contact":"...","reponse":"...","lien":"..."}}
Une relance marquée « (prévue) » n'est pas faite. Mets "" quand une case est vide. Les dates au format AAAA-MM-JJ.
Réponds UNIQUEMENT par un bloc ```json contenant la liste."""


def lancer_lecture_excel() -> int:
    ou = (f"Identifiant du fichier : {config.EXCEL_URI} (lis-le avec read_resource)." if config.EXCEL_URI else
          "Trouve-le en parcourant le drive depuis drive:///users/me (sharepoint_search ne le trouve pas).")

    async def apres(did: int, res: claude.Resultat) -> None:
        val = claude.premier_json(res.texte)
        lignes = val if isinstance(val, list) else [val] if isinstance(val, dict) else []
        lignes = [l for l in lignes if isinstance(l, dict) and l.get("entreprise")]
        if lignes:
            _garder_copie(lignes, db.now_iso())
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='Excel lu mais aucune ligne reconnue.' WHERE id=?", did)

    return demandes.creer("candidatures", "excel", "Actualiser : relire l'Excel", PROMPT_EXCEL.format(ou=ou), apres)


@router.post("/candidatures/actualiser", response_class=HTMLResponse)
async def actualiser(request: Request) -> HTMLResponse:
    did = lancer_lecture_excel()
    return _web().fragment(request, "partials/demande.html", d=demandes.lire(did), cible="flottant")


# --- Écriture dans l'Excel ------------------------------------------------------------

PROMPT_ECRIRE = """Mets à jour l'Excel « Suivi de Candidatures.xlsx » de Léo (OneDrive) avec des modifications qu'il a validées.
Procédure stricte, dans cet ordre :
1) read_resource avec l'URI {uri}?as=file : tu obtiens le chemin du fichier téléchargé et sa « version ».
2) Lance {script} "<chemin téléchargé>" {num}
   Le script applique lui-même les modifications et affiche un JSON.
3) Si "ok" est false : n'envoie rien, réponds « Rien écrit : <raison> ».
4) Sinon un seul sharepoint_update_file : driveId et itemId tirés de l'URI {uri} (file:///<driveId>/<itemId>),
   contentBase64 = la valeur "reference" du JSON telle quelle, expectedBytes = "octets", ifVersion = la version lue en 1.
5) Réponds en une ligne : « OK : » suivi des éléments de "fait », ou « Rien écrit : raison »."""


SCRIPT_EXCEL = config.MODES_DIR / "excel" / "tools" / "excel_maj.sh"


def ecrire_excel(ops: list[dict], libelle: str, k: str = "") -> str:
    """Lance l'écriture dans l'Excel (si activée). Renvoie le bout de toast à afficher."""
    if not (config.EXCEL_WRITE and config.EXCEL_URI):
        return " · à reporter dans l'Excel"
    from ..excel_maj import TRAVAIL
    TRAVAIL.mkdir(parents=True, exist_ok=True)
    num = time.time_ns() // 1000                                # numéro unique des fichiers de travail
    (TRAVAIL / f"{num}.json").write_text(json.dumps(ops, ensure_ascii=False), encoding="utf-8")

    async def apres(did: int, res: claude.Resultat) -> None:
        if res.texte.strip().startswith("OK"):
            copie_appliquer(ops)                 # la copie suit, sans relire l'Excel
        else:
            db.run("UPDATE demandes SET statut='erreur' WHERE id=?", did)
        for f in (TRAVAIL / f"{num}.json", TRAVAIL / f"{num}.xlsx"):
            f.unlink(missing_ok=True)

    did = demandes.creer("excel", f"excel_ecrire:{num}", f"Excel · {libelle}",
                         PROMPT_ECRIRE.format(uri=config.EXCEL_URI, num=num, script=SCRIPT_EXCEL), apres)
    if k:
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "demande", str(did))
    return " · Excel en cours de mise à jour"


# --- Chat (entreprise démarchée ou candidature) ----------------------------------------

RACCOURCIS = [("Qui contacter ?", "Qui contacter chez eux pour une alternance ou un stage (poste, service) ? Donne-moi une recherche LinkedIn toute prête à faire moi-même."),
              ("Message d'approche", "Écris-moi un message LinkedIn court pour proposer ma candidature en alternance (cybersécurité)."),
              ("Lettre de motivation", "Rédige ma lettre de motivation pour une candidature spontanée chez eux.")]


def chat_messages(k: str) -> list[dict]:
    out = []
    for m in db.rows("SELECT * FROM messages WHERE candidature=? ORDER BY id", k):
        if m["role"] == "demande":
            d = demandes.lire(int(m["texte"]))
            if d:
                out.append({"role": "demande", "d": d, "id": m["id"]})
        elif m["role"] == "proposition":
            out.append({"role": "proposition", "a": json.loads(m["texte"]), "id": m["id"]})
        elif m["role"] == "ultron":
            texte, _, brouillons = demandes.decouper(m["texte"])
            out.append({"role": "ultron", "texte": texte, "brouillons": brouillons, "id": m["id"]})
        else:
            out.append({"role": m["role"], "texte": m["texte"], "id": m["id"]})
    return out


def _sujet(k: str) -> dict | None:
    """La candidature (Excel) ou l'entreprise démarchée derrière une clé de chat."""
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if c:
        return {"entreprise": c["entreprise"], "candidature": {"poste": c["poste"], "statut": c["statut"]}, "ligne_excel": c["excel"]}
    e = db.row("SELECT * FROM entreprises WHERE cle=?", k)
    if e:
        return {"entreprise": e["nom"], "demarchage": {k2: e[k2] for k2 in ("domaine", "ville", "site", "statut")}}
    return None


def _prompt_chat(k: str, sujet: dict, question: str) -> str:
    hist = db.rows("SELECT role, texte FROM messages WHERE candidature=? AND role IN ('moi','ultron','recap') ORDER BY id DESC LIMIT 16", k)
    hist.reverse()
    anciens = db.row("SELECT count(*) n FROM messages WHERE candidature=? AND role IN ('moi','ultron')", k)["n"]
    ctx = dict(sujet, historique=hist, messages_plus_anciens_non_inclus=max(0, anciens - 16))
    return (demandes.entete("candidatures · chat " + sujet["entreprise"])
            + "Contexte :\n```json\n" + json.dumps(ctx, ensure_ascii=False, default=str)[:20000] + "\n```\n"
            + "CV de Léo :\n" + (cv_texte()[:5000] or "(absent)") + "\n\n" + demandes.ACTIONS_DOC
            + "\nSi Léo colle un mail reçu : dis ce qu'il signifie, propose une réponse en ```brouillon et l'action statut_candidature."
            + "\nUne lettre ou un message à envoyer : dans un bloc ```brouillon. Jamais LinkedIn toi-même : donne une recherche à faire."
            + "\nRéponds court, en français.\n\nMessage de Léo : " + question)


@router.post("/candidatures/chat/{k}", response_class=HTMLResponse)
def chat_envoyer(request: Request, k: str, message: str = Form(...)) -> HTMLResponse:
    sujet = _sujet(k)
    if not sujet or not message.strip():
        return HTMLResponse("")
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "moi", message.strip()[:8000])

    async def apres(did: int, res: claude.Resultat) -> None:
        _, acts, _ = demandes.decouper(res.texte)
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "ultron", res.texte)
        for a in acts:
            db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "proposition", json.dumps(a, ensure_ascii=False))
        db.run("DELETE FROM messages WHERE candidature=? AND role='demande' AND texte=?", k, str(did))
        db.run("DELETE FROM demandes WHERE id=?", did)          # la réponse est gardée dans le chat

    did = demandes.creer("candidatures", f"chat:{k}", message.strip()[:120], _prompt_chat(k, sujet, message.strip()), apres)
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "demande", str(did))
    return chat(request, k)


@router.get("/candidatures/chat/{k}", response_class=HTMLResponse)
def chat(request: Request, k: str) -> HTMLResponse:
    msgs = chat_messages(k)
    attente = any(m["role"] == "demande" and m["d"]["statut"] == "en_cours" for m in msgs)
    return _web().fragment(request, "partials/cand_chat.html", k=k, messages=msgs, attente=attente)


@router.post("/candidatures/proposer/{k}", response_class=HTMLResponse)
def proposer(request: Request, k: str, statut: str = Form(...)) -> HTMLResponse:
    """Boutons Entretien / Refusé : récap direct dans le chat (sans appeler Claude)."""
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if c:
        a = {"action": "statut_candidature", "entreprise": c["entreprise"], "statut": statut, "date": db.now_local().date().isoformat()}
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "proposition", json.dumps(a, ensure_ascii=False))
    return chat(request, k)


REMERCIEMENT = ("Proposition de réponse, à envoyer toi-même :\n```brouillon\nMerci pour votre retour. Pourriez-vous me dire ce qui "
                "a manqué à ma candidature ? Cela m'aidera pour la suite.\nLéo Dupuy\n```")


@router.post("/candidatures/proposition/{mid}", response_class=HTMLResponse)
def valider_proposition(request: Request, mid: int) -> HTMLResponse:
    from .. import actions
    m = db.row("SELECT * FROM messages WHERE id=? AND role='proposition'", mid)
    if not m:
        return HTMLResponse("")
    a = json.loads(m["texte"])
    if not a.get("fait"):
        try:
            a["msg"] = actions.executer(a)
        except ValueError as e:
            a["msg"] = f"Impossible : {e}"
        a["fait"] = db.now_iso()[11:16]
        db.run("UPDATE messages SET texte=? WHERE id=?", json.dumps(a, ensure_ascii=False), mid)
        if a.get("statut") == "Refusé" and not a["msg"].startswith("Impossible"):
            # Refus : le chat part, il ne reste que la réponse à envoyer (effacée dès que l'Excel est à jour)
            db.run("DELETE FROM messages WHERE candidature=? AND role IN ('moi','ultron','proposition','recap')", m["candidature"])
            db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", m["candidature"], "recap", "Validé : " + actions.recap(a))
            db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", m["candidature"], "ultron", REMERCIEMENT)
    resp = chat(request, m["candidature"])
    resp.headers["HX-Trigger"] = "ultron-maj"
    return resp
